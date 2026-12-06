# Difficulty

MiniChain retargets after every block with an exponential moving average of the time between blocks.

`avg = alpha * interval + (1 - alpha) * previous_avg`

`next_target = previous_target * int(avg) / target_block_time`

A larger target is an easier block. Two limits apply after that ratio:

- The target cannot move by more than 25 percent in one block.
- The target cannot rise above four times the genesis target, so difficulty cannot fall below one quarter of the genesis difficulty.

`save()` stores `target_block_time` and `alpha` in the SQLite metadata table. `load()` restores them and rebuilds `avg_block_time` and `current_target` by replaying canonical timestamps. It does not check that historical block targets were produced by the current formula, so an older snapshot still loads. The next block is accepted at the rebuilt target.

A snapshot that has no difficulty metadata uses the `target_block_time` and `alpha` from the `genesis.json` in the working directory, then replays timestamps the same way.

`target_block_time` must be a positive integer. `alpha` must be a number in `(0, 1]`. An invalid value in genesis stops startup. An invalid value in a snapshot makes `load()` raise `ValueError`.

Committing `target_block_time` and `alpha` into the genesis block hash is not part of this rule. Nodes that disagree on those two values can still share a genesis hash.
