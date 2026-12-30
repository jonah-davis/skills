---
name: asd-ste100-writing
description: Draft or revise Simplified Technical English for technical manuals and procedures, and review vocabulary using local ASD-STE100 Issue 9 word lists.
license: MIT
metadata:
  author: Hermes Agent
---

# Simplified Technical English

Identify the audience, equipment, and purpose. Separate instructions from descriptions. Keep the sequence of operations, units, conditions, and safety information from the source. Use a consistent name for each part and a direct verb for each instruction.

## Check a draft

Use Python 3.9 or later. From this skill directory, run the following commands with paths to your draft and your authorized local Issue 9 word lists. No dictionary is bundled. The helper expects UTF-8 files named `dictionary-approved.md` and `dictionary-unapproved.md`. Each entry occupies one line. The formats are `HEADWORD (pos) = explanation` and `headword (pos) -> guidance`. The helper also recognizes approved entries with no part-of-speech label.

```text
python scripts/ste_check.py DICT_DIR lookup "multiword term" word
python scripts/ste_check.py DICT_DIR check draft.md --tn "sensor housing"
```

Repeat `--tn` for each justified technical noun or verb. The checker matches exact headwords and declared terms, including phrases, without guessing inflections. It lists unmatched vocabulary, entries with both approved and unapproved uses, and sentence-length estimates over 15 words. Review flagged inflections against the source dictionary. A successful run means the report was produced.

Review the approved meaning and part of speech of each term. Verify technical terms, grammar, sentence length and warnings against the applicable specification. If the word lists are unavailable, identify the draft as pending vocabulary review.

## Attribution and license

Adapted from the Hermes Agent skill `asd-ste100-writing`, distributed under the MIT License.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
