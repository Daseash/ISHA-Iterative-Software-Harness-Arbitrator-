# ISHA Real-World Deployment Test

Ran 5 live cases; **0/5 resolved** by the repo's own test suite.

| Case | Resolved | Patch (chars) | Critic | Time (s) |
|---|---|---|---|---|
| pylint__pr-11947 | no | 0 | - | 1.5 |
| pylint__pr-11821 | no | 0 | None | 247.5 |
| pylint__pr-11945 | no | 0 | - | 0.5 |
| marshmallow__pr-3084 | no | 0 | None | 50.7 |
| marshmallow__pr-3082 | no | 0 | None | 88.0 |

## Non-resolved cases (with the honest reason)
- **pylint__pr-11947**: baseline test_patch failed: error: tests/functional/r/regression_04/regression_11946.py: does not exist in index
- **pylint__pr-11821**: no patch produced
- **pylint__pr-11945**: baseline test_patch failed: error: tests/functional/n/no/no_member_super_typevar.py: does not exist in index
- **marshmallow__pr-3084**: no patch produced
- **marshmallow__pr-3082**: no patch produced
