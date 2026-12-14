# PR Draft: astropy/astropy#21072 — VOUnit: an unquoted unknown unit permanently blocks its quoted form (`'electron'`) in the same process

Closes https://github.com/astropy/astropy/issues/21072

## Policy & AI Disclosure
- **Repo Policy**: Astropy AI policy (welcome with human review & disclosure)
- **Disclosure**: Generated with assistance from ISHA autonomous software engineering harness; requires human line-by-line review before opening publicly.

## Local Test Verification
- **Status**: `NEEDS_REVIEW`
```text
._bootstrap>", line 1204, in _gcd_import
  File "<frozen importlib._bootstrap>", line 1176, in _find_and_load
  File "<frozen importlib._bootstrap>", line 1126, in _find_and_load_unlocked
  File "<frozen importlib._bootstrap>", line 241, in _call_with_frames_removed
  File "<frozen importlib._bootstrap>", line 1204, in _gcd_import
  File "<frozen importlib._bootstrap>", line 1176, in _find_and_load
  File "<frozen importlib._bootstrap>", line 1147, in _find_and_load_unlocked
  File "<frozen importlib._bootstrap>", line 690, in _load_unlocked
  File "<frozen importlib._bootstrap_external>", line 940, in exec_module
  File "<frozen importlib._bootstrap>", line 241, in _call_with_frames_removed
  File "/home/runner/work/ISHA-Iterative-Software-Harness-Arbitrator-/ISHA-Iterative-Software-Harness-Arbitrator-/results/gsoc_pr_drafts/_work/astropy__21072/astropy/__init__.py", line 13, in <module>
    from astropy.utils.system_info import system_info
  File "/home/runner/work/ISHA-Iterative-Software-Harness-Arbitrator-/ISHA-Iterative-Software-Harness-Arbitrator-/results/gsoc_pr_drafts/_work/astropy__21072/astropy/utils/__init__.py", line 21, in <module>
    from .shapes import *
  File "/home/runner/work/ISHA-Iterative-Software-Harness-Arbitrator-/ISHA-Iterative-Software-Harness-Arbitrator-/results/gsoc_pr_drafts/_work/astropy__21072/astropy/utils/shapes.py", line 453
    def unbroadcast[DT: np.generic](array: NDArray[DT]) -> NDArray[DT]:
                   ^
SyntaxError: expected '('
```

## Canonical Patch
```diff
diff --git a/astropy/units/format/vounit.py b/astropy/units/format/vounit.py
index a39174a..47f0711 100644
--- a/astropy/units/format/vounit.py
+++ b/astropy/units/format/vounit.py
@@ -150,7 +150,7 @@ class VOUnit(Base, _GenericParserMixin):
 
             if name.startswith("'"):
                 return def_unit(
-                    [name[1:-1], name],
+                    name,
                     format={"vounit": name},
                     namespace=cls._custom_units,
                 )
```

## Manual PR Command (Run Only After Human Review)
```bash
# git apply results/gsoc_pr_drafts/astropy__21072/patch.diff
# gh pr create --repo astropy/astropy --title "fix: VOUnit: an unquoted unknown unit permanently blocks its quot" --body-file results/gsoc_pr_drafts/astropy__21072/PR_DRAFT.md
```
