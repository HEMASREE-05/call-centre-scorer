# Test Log

## Environment note

Testing was attempted on 18 December 2026. Python and a Python launcher are not currently available on the Windows PATH in this workspace, so Streamlit, Groq, Pandas, and live AI tests could not be executed successfully. The CSV and source files were validated with available local tooling where possible. No test is marked as passed unless it was actually executed.

## Executed test: sample CSV validation

Executed with Windows PowerShell `Import-Csv`.

| Test case | Description | Expected result | Actual result | Pass/Fail |
|---|---|---|---|---|
| CSV-01 | Validate sample CSV column names and record count | Exactly six required columns and at least 40 records | Passed validation: 6 columns and 40 records found | Pass |
| CSV-02 | Validate required column values | Every row has required call fields and a valid Yes/No resolution | All 40 rows contain values in all six columns; resolved values are Yes or No | Pass |

## Tests requiring Python

| Test case | Description | Expected result | Actual result | Pass/Fail |
|---|---|---|---|---|
| 1 | Normal customer conversation | Summary has issue/action/outcome, checklist is validated and coaching tip is produced | Not executed: Python unavailable | Not Run |
| 2 | Customer complaint | Complaint is identified and empathy/resolution are assessed from exact transcript text | Not executed: Python unavailable | Not Run |
| 3 | Very short call | No crash; missing evidence is scored No | Not executed: Python unavailable | Not Run |
| 4 | Missing greeting | Greeting is scored No | Not executed: Python unavailable | Not Run |
| 5 | Missing verification | Verification is scored No | Not executed: Python unavailable | Not Run |
| 6 | Missing empathy | Empathy is scored No | Not executed: Python unavailable | Not Run |
| 7 | Unresolved customer issue | Outcome is explicitly unresolved and resolution checklist is No if unsupported | Not executed: Python unavailable | Not Run |
| 8 | Invalid CSV file | Clear invalid CSV error and no application crash | Not executed: Python unavailable | Not Run |
| 9 | Transcript containing crosstalk | Crosstalk is handled conservatively and unsubstantiated scores are rejected | Not executed: Python unavailable | Not Run |
| 10 | Transcript with missing speaker labels | Missing labels do not cause hallucinated attribution | Not executed: Python unavailable | Not Run |

## Quote-validation tests

These tests cover the critical independent validation rule:

| Test | Expected result | Status |
|---|---|---|
| Yes score with exact transcript quote | Accept and display Yes | Not Run |
| Yes score with invented quote | Convert to No and clear quote | Not Run |
| Yes score with empty quote | Convert to No | Not Run |
| Malformed checklist JSON | Show clear invalid JSON response | Not Run |
| No score | Preserve No and no requirement for a valid quote | Not Run |

## One prompt improvement

An initial checklist prompt weakness was identified: it said to return JSON but did not explicitly instruct the model to quote only exact transcript text or to treat crosstalk and missing speaker labels conservatively.

**Original weakness:** exact quote and uncertain-attribution behaviour were under-specified.

**Improvement applied:** `prompts/checklist_prompt.txt` was updated to require exact substrings, require `No` when evidence is absent or unclear, and instruct conservative scoring for crosstalk or missing speaker labels.

**Before/after execution:** No live before/after run was executed because Groq credentials and a working Python environment were unavailable. This section must not be interpreted as a measured improvement.

## Re-test status

Re-test execution is pending in an environment with Python 3.10 or later and a valid Groq API key.
