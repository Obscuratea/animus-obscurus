from __future__ import annotations

import contextlib
import io
import time
import unittest
from unittest import mock

from animus import db, library, ratings, resolver
from tests import libhelp as h
from tests.anilist_fixtures import CANDS, NODES

NEED = "tests/fixtures/anilist not recorded (run tests/record_fixtures.py)"
REAL_WAKE = resolver.wake
BY_TERM = {v["term"]: v["media"] for v in (CANDS or {}).values() if v["term"]}


def fake_batch(field, keys, size):
    """gql_batch over the recorded answers: searches by term, SEASON_FIELDS nodes by id; nothing else is known."""
    out = {}
    for k in keys:
        q = field(k)
        if "search:" in q:
            out[k] = {"media": BY_TERM.get(k, []) if "type:ANIME" in q else []}
        elif "relations" in q:
            out[k] = NODES.get(str(k))
        else:
            out[k] = None
    return out


def fake_gql(query, variables, key="Media", background=False, cost=1):
    node = NODES.get(str(variables.get("id")))
    if node is None:
        raise RuntimeError("not recorded")
    return node


@unittest.skipIf(NODES is None or CANDS is None, NEED)
class Resolver(unittest.TestCase):
    def setUp(self):
        self.tmp = h.open_temp()
        for p in (mock.patch.object(ratings, "want_rating"), mock.patch.object(resolver, "wake")):
            p.start()
            self.addCleanup(p.stop)
        resolver.resolve_state.update(running=False, phase="", done=0, total=0, error="")

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def run_with_fixtures(self):
        with mock.patch("animus.anilist.gql_batch", side_effect=fake_batch), \
                mock.patch("animus.anilist.gql", side_effect=fake_gql):
            resolver.run_once()

    def test_match_and_chain(self):
        sid = library.create_show("anime", title="Frieren")["shows"][0]["id"]
        eid = h.entries(sid)[0]["id"]
        library.set_progress(sid, [{"entry_id": eid, "watched": 4}])
        self.run_with_fixtures()
        self.assertEqual(resolver.resolve_state["error"], "")
        es = h.entries(sid)
        self.assertEqual([(e["media_id"], e["season"], e["counted"]) for e in es if e["kind"] == "season"],
                         [(154587, 1, 1), (182255, 2, 1), (209939, 3, 1)])
        self.assertEqual(es[0]["id"], eid)
        self.assertEqual(es[0]["watched"], 4)
        self.assertEqual(es[0]["match_conf"], 0.87)
        optional = {e["media_id"]: e for e in es if not e["on_list"]}
        self.assertEqual(set(optional), {170068, 189513, 206425})   # side-story ONAs of S1 and S2 (the chibi shorts)
        self.assertTrue(all(e["counted"] == 0 and e["kind"] == "ona" for e in optional.values()))
        row = db.conn().execute("SELECT root_media, chain_at FROM shows WHERE id = ?", (sid,)).fetchone()
        self.assertEqual(row["root_media"], 154587)
        self.assertIsNotNone(row["chain_at"])
        status = library.list_shows("anime")["shows"][0]["status"]
        self.assertEqual(status, "watching")
        # a second run with everything fresh asks AniList nothing about the chain
        calls = []
        with mock.patch("animus.anilist.gql_batch", side_effect=lambda f, k, s: calls.append(f(k[0])) or fake_batch(f, k, s)), \
                mock.patch("animus.anilist.gql", side_effect=fake_gql):
            resolver.run_once()
        self.assertFalse([q for q in calls if "relations" in q and "154587" in q])

    def test_manual_match_is_kept(self):
        h.media(4224)
        sid, (eid,) = h.show("Frieren", entries=[{"media_id": 4224, "query": "Frieren", "match_manual": 1, "match_conf": 1.0}])
        self.run_with_fixtures()
        self.assertEqual(h.entries(sid)[0]["media_id"], 4224)

    def test_resolver_offline(self):
        sid = library.create_show("anime", title="Frieren")["shows"][0]["id"]
        before = h.entries(sid)
        with mock.patch("animus.anilist.gql", side_effect=OSError("network is down")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            resolver.run_once()
        self.assertIn("resolve failed: network is down", out.getvalue())
        self.assertIn("network is down", resolver.resolve_state["error"])
        self.assertFalse(resolver.resolve_state["running"])
        self.assertEqual(h.entries(sid), before)
        # the next wake tries again (and this time AniList answers)
        self.run_with_fixtures()
        self.assertEqual(resolver.resolve_state["error"], "")
        self.assertEqual(h.entries(sid)[0]["media_id"], 154587)

    def test_wake_sets_event(self):
        resolver.wake_event.clear()
        REAL_WAKE()
        self.assertTrue(resolver.wake_event.is_set())

    def test_loop_runs_again_after_an_error(self):
        runs = []

        def fake_run():
            runs.append(1)
            resolver.resolve_state["error"] = "AniList is down"
        with mock.patch.object(resolver, "SETTLE", 0), mock.patch.object(resolver, "EVERY", 0), \
                mock.patch.object(resolver, "run_once", side_effect=fake_run):
            resolver.loop(max_runs=3)
        self.assertEqual(len(runs), 3)

    def test_manga_no_match_waits_a_day(self):
        sid = library.create_show("manga", title="Nothing Like This")["shows"][0]["id"]
        calls = []
        with mock.patch("animus.anilist.gql_batch", side_effect=lambda f, k, s: calls.append(k) or fake_batch(f, k, s)):
            resolver.run_once()
            n = len(calls)
            self.assertGreater(n, 0)
            e = h.entries(sid)[0]
            self.assertIsNone(e["media_id"])
            self.assertIsNotNone(e["match_at"])
            resolver.run_once()   # asked again only after NEG_RETRY
            self.assertEqual(len(calls), n)

    def test_lone_movie_joins_its_series(self):
        h.media(1, title="Toradora!", relations=[{"id": 2, "rel": "SIDE_STORY", "format": "OVA", "en": "Toradora! OVA",
                                                   "ro": "Toradora! OVA"}])
        h.media(2, format="OVA", episodes=1, title="Toradora! OVA",
                relations=[{"id": 1, "rel": "PARENT", "format": "TV", "en": "Toradora!", "ro": "Toradora!"}])
        tv, _ = h.show("Toradora!", entries=[{"media_id": 1, "watched": 25, "match_conf": None}])
        ova, _ = h.show("Toradora! OVA", entries=[{"media_id": 2, "kind": "ova", "watched": 1}], rating=8)
        with mock.patch("animus.anilist.gql_batch", side_effect=AssertionError("all saved")), \
                mock.patch("animus.anilist.gql", side_effect=AssertionError("all saved")):
            resolver.sync_chains()
        self.assertEqual([(e["media_id"], e["watched"]) for e in h.entries(tv)], [(1, 25), (2, 1)])
        self.assertIsNone(db.conn().execute("SELECT id FROM shows WHERE id = ?", (ova,)).fetchone())
        self.assertEqual(db.conn().execute("SELECT rating FROM shows WHERE id = ?", (tv,)).fetchone()[0], 8)

    def test_migrated_rows_without_relations_get_linked(self):
        """Task 4 migration: media rows with no relations but a fresh node_at, shows with a fresh chain_at."""
        h.media(154587, title="Frieren: Beyond Journey's End")
        with db.tx() as c:
            c.execute("UPDATE media SET relations = NULL WHERE id = 154587")
        sid, (eid,) = h.show("Frieren", entries=[{"media_id": 154587, "watched": 28, "match_conf": None}],
                             chain_at=int(__import__("time").time()))
        self.run_with_fixtures()
        es = h.entries(sid)
        self.assertEqual([e["media_id"] for e in es if e["kind"] == "season"], [154587, 182255, 209939])
        self.assertEqual((es[0]["id"], es[0]["watched"]), (eid, 28))
        self.assertTrue(any(not e["on_list"] for e in es))
        self.assertIsNotNone(db.conn().execute("SELECT relations FROM media WHERE id = 154587").fetchone()[0])


def plain_node(i, format="TV"):
    return {"id": i, "format": format, "status": "FINISHED", "episodes": 12, "nextAiringEpisode": None,
            "title": {"romaji": f"Alone {i}", "english": f"Alone {i}", "native": None}, "relations": {"edges": []}}


class ResolverOwnData(unittest.TestCase):
    """Resolver cases that need no recorded AniList answers."""

    def setUp(self):
        self.tmp = h.open_temp()
        for p in (mock.patch.object(ratings, "want_rating"), mock.patch.object(resolver, "wake"),
                  mock.patch.object(library, "wake_resolver"), mock.patch.object(library, "wake_friends")):
            p.start()
            self.addCleanup(p.stop)
        resolver.resolve_state.update(running=False, phase="", done=0, total=0, error="")

    def tearDown(self):
        db.close()
        self.tmp.cleanup()

    def run_with(self, nodes, seen=None):
        """One pass where AniList knows `nodes` ({id: node}); every batch call is noted in `seen` as (phase, done, ids)."""
        def batch(field, keys, size):
            if seen is not None:
                seen.append((resolver.resolve_state["phase"], resolver.resolve_state["done"], list(keys)))
            return {k: nodes.get(k) if "relations" in field(k) else None for k in keys}

        def one(query, variables, key="Media", background=False, cost=1):
            return nodes.get(variables["id"])
        with mock.patch("animus.anilist.gql_batch", side_effect=batch), mock.patch("animus.anilist.gql", side_effect=one), \
                contextlib.redirect_stdout(io.StringIO()):   # "seasons failed" for ids AniList doesn't know
            resolver.run_once()
        self.assertEqual(resolver.resolve_state["error"], "")

    def test_movie_added_offline_gets_its_kind(self):
        with mock.patch("animus.anilist.gql", side_effect=OSError("down")), contextlib.redirect_stdout(io.StringIO()):
            sid = library.create_show("anime", media_id=900)["shows"][0]["id"]
        self.assertEqual(h.entries(sid)[0]["kind"], "season")   # nothing to go on yet
        self.run_with({900: plain_node(900, "MOVIE")})
        e = h.entries(sid)[0]
        self.assertEqual((e["kind"], e["season"], e["part"]), ("movie", None, None))
        self.run_with({900: plain_node(900, "MOVIE")})   # and it stays a movie
        self.assertEqual(h.entries(sid)[0]["kind"], "movie")

    def test_linking_counts_while_it_asks(self):
        for i in range(1, 31):
            h.show(f"Alone {i}", entries=[{"media_id": i, "on_list": 1}])
        seen = []
        self.run_with({i: plain_node(i) for i in range(1, 31)}, seen)
        linking = [(done, ids) for phase, done, ids in seen if phase == "Linking seasons"]
        self.assertEqual([done for done, _ in linking], [0, resolver.CHAIN_GROUP])
        self.assertEqual(len(linking[1][1]), 30 - resolver.CHAIN_GROUP)

    def test_gone_ids_wait_a_day(self):
        h.show("Gone", entries=[{"media_id": 777, "on_list": 1}])
        seen = []
        self.run_with({}, seen)
        self.assertTrue(any(777 in ids for _, _, ids in seen))
        seen.clear()
        self.run_with({}, seen)
        self.assertFalse(any(777 in ids for _, _, ids in seen))
        later = time.time() + 86400 + 5
        with mock.patch("animus.resolver.time.time", return_value=later):
            self.run_with({}, seen)
        self.assertTrue(any(777 in ids for _, _, ids in seen))


if __name__ == "__main__":
    unittest.main()
