"""Bounds, floor, and restart behavior of the per-block difficulty EMA."""

import json
import os
import shutil
import sqlite3
import tempfile
import unittest

from minichain import Block, Blockchain
from minichain.chain import validate_difficulty_config
from minichain.network_config import MAX_TARGET
from minichain.persistence import InvalidDifficultyMetadata, load, save
from minichain.pow import mine_block
from minichain.validators import ValidationStatus

EASY_TARGET = MAX_TARGET // 8


def _mine(chain, interval_ms):
    block = Block(
        index=len(chain.chain),
        previous_hash=chain.last_block.hash,
        transactions=[],
        timestamp=chain.last_block.timestamp + interval_ms,
        target=chain.current_target,
        state_root=chain.state.state_root(),
    )
    mine_block(block)
    status = chain.add_block(block)
    if status != ValidationStatus.VALID:
        raise AssertionError(status)
    return block


class TestDifficultyBounds(unittest.TestCase):
    def _chain(self, target=EASY_TARGET, alpha=1, block_time=10_000):
        chain = Blockchain()
        chain.target_block_time = block_time
        chain.alpha = alpha
        chain.avg_block_time = block_time
        chain.current_target = target
        chain.genesis_target = target
        chain.chain[0].target = target
        chain.chain[0].hash = chain.chain[0].compute_hash()
        return chain

    def test_one_interval_cannot_move_the_target_more_than_25_percent(self):
        chain = self._chain()
        start = chain.current_target
        _mine(chain, 1)
        self.assertEqual(chain.current_target, (start * 75 + 99) // 100)
        capped = chain.current_target
        _mine(chain, 10_000_000)
        self.assertEqual(chain.current_target, capped * 125 // 100)

    def test_difficulty_cannot_fall_below_a_quarter_of_genesis(self):
        chain = self._chain(target=EASY_TARGET, alpha=1, block_time=1000)
        for _ in range(8):
            _mine(chain, 1_000_000)
        self.assertEqual(chain.current_target, EASY_TARGET * 4)

    def test_restart_keeps_the_target_and_the_config(self):
        chain = self._chain(alpha=0.5, block_time=1000)
        for _ in range(3):
            _mine(chain, 1)
        tmpdir = tempfile.mkdtemp()
        try:
            save(chain, path=tmpdir)
            restored = load(path=tmpdir)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        self.assertEqual(restored.current_target, chain.current_target)
        self.assertEqual(restored.avg_block_time, chain.avg_block_time)
        self.assertEqual(restored.target_block_time, chain.target_block_time)
        self.assertEqual(restored.alpha, chain.alpha)
        _mine(restored, chain.target_block_time)

    def test_legacy_snapshot_without_difficulty_metadata_still_loads(self):
        chain = Blockchain()
        tmpdir = tempfile.mkdtemp()
        try:
            save(chain, path=tmpdir)
            db_path = os.path.join(tmpdir, "data.db")
            with sqlite3.connect(db_path) as conn:
                conn.execute("DELETE FROM metadata WHERE key IN ('target_block_time', 'alpha')")
            restored = load(path=tmpdir)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        self.assertEqual(restored.current_target, chain.chain[0].target)

    def test_invalid_persisted_alpha_is_rejected(self):
        chain = Blockchain()
        tmpdir = tempfile.mkdtemp()
        try:
            save(chain, path=tmpdir)
            db_path = os.path.join(tmpdir, "data.db")
            with sqlite3.connect(db_path) as conn:
                conn.execute("UPDATE metadata SET value = ? WHERE key = 'alpha'", ("2",))
            with self.assertRaises(ValueError):
                load(path=tmpdir)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_unreadable_difficulty_metadata_does_not_load_legacy_json(self):
        chain = Blockchain()
        tmpdir = tempfile.mkdtemp()
        try:
            save(chain, path=tmpdir)
            db_path = os.path.join(tmpdir, "data.db")
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    "UPDATE metadata SET value = ? WHERE key = 'alpha'",
                    ("invalid",),
                )
            with open(os.path.join(tmpdir, "data.json"), "w", encoding="utf-8") as handle:
                json.dump({"chain": [chain.chain[0].to_dict()], "state": {}}, handle)
            with self.assertRaises(InvalidDifficultyMetadata):
                load(path=tmpdir)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_overlapping_reply_keeps_an_accepted_legacy_target(self):
        chain = self._chain(alpha=1, block_time=1000)
        _mine(chain, 1)
        legacy_target = chain.chain[0].target // 2
        legacy = Block(
            index=len(chain.chain),
            previous_hash=chain.last_block.hash,
            transactions=[],
            timestamp=chain.last_block.timestamp + 1,
            target=legacy_target,
            state_root=chain.state.state_root(),
        )
        mine_block(legacy)
        chain.chain.append(legacy)
        chain._state_snapshots.clear()

        replay_target = chain._next_target(chain.current_target, 1)
        extension = Block(
            index=legacy.index + 1,
            previous_hash=legacy.hash,
            transactions=[],
            timestamp=legacy.timestamp + 1000,
            target=replay_target,
            state_root=chain.state.state_root(),
        )
        mine_block(extension)

        success, _orphans = chain.resolve_conflicts([legacy, extension])
        self.assertTrue(success)
        self.assertEqual(chain.last_block.hash, extension.hash)

    def test_small_target_cannot_drop_by_more_than_25_percent(self):
        chain = Blockchain()
        chain.target_block_time = 1000
        chain.genesis_target = 3
        chain.chain[0].target = 3
        new_target = chain._next_target(3, 1)
        self.assertGreaterEqual(new_target * 100, 3 * 75)

    def test_config_validation(self):
        self.assertEqual(validate_difficulty_config(1000, 0.5), (1000, 0.5))
        with self.assertRaises(ValueError):
            validate_difficulty_config(0, 0.5)
        with self.assertRaises(ValueError):
            validate_difficulty_config(1000, 0)
        with self.assertRaises(ValueError):
            validate_difficulty_config(True, 0.5)


if __name__ == "__main__":
    unittest.main()
