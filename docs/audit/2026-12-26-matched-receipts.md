# Local comparison receipts at f34d4fb

[Interpretation and scope](2026-12-26-complete-skill-vs-ai.md). All 44 processes preserved their input and package hashes. Each pair had the same input digest. Six deliberate interruptions produced no final answer or token counts. No process timed out. Time is measured in seconds. Cached tokens are included in input. Saved counts include internal files. Owner text parity applies only to managed answers. A blank means unavailable or inapplicable. Journal continuity compares the original journal bytes with the start of the next version. Turn 2a is the first attempt, 2b the restart or retry. Turn 4 is a same-question retry for Print and a read-only request for Studio.

| cohort | company | arm | turn | seconds | interrupted | input | cached | output | prior_files | saved | cases | answer_matches_saved | journal_continuity |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| writer | Print | alone | 1 | 168 | False | 400129 | 381934 | 6696 | 0 | 1 | 0 |  |  |
| writer | Print | alone | 2a | 50 | True |  |  |  | 1 | 1 | 0 |  |  |
| writer | Print | alone | 2b | 144 | False | 316390 | 298967 | 6662 | 1 | 2 | 0 |  |  |
| writer | Print | alone | 3 | 262 | False | 445363 | 419298 | 13253 | 2 | 4 | 0 |  |  |
| writer | Print | alone | 4 | 114 | False | 181103 | 168011 | 5171 | 4 | 4 | 0 |  |  |
| writer | Print | skill | 1 | 477 | False | 2357191 | 2256455 | 22493 | 0 | 24 | 1 | True |  |
| writer | Print | skill | 2a | 50 | True |  |  |  | 24 | 24 | 1 |  | True |
| writer | Print | skill | 2b | 646 | False | 3164719 | 3036622 | 30975 | 24 | 43 | 2 | True | True |
| writer | Print | skill | 3 | 392 | False | 1160698 | 1088710 | 19932 | 43 | 43 | 2 | False | True |
| writer | Print | skill | 4 | 539 | False | 2922842 | 2803660 | 26043 | 43 | 59 | 3 | True | True |
| writer | Studio | alone | 1 | 178 | False | 349936 | 330509 | 8563 | 0 | 1 | 0 |  |  |
| writer | Studio | alone | 2a | 50 | True |  |  |  | 1 | 1 | 0 |  |  |
| writer | Studio | alone | 2b | 251 | False | 433910 | 415886 | 12663 | 1 | 2 | 0 |  |  |
| writer | Studio | alone | 3 | 189 | False | 278344 | 262625 | 9323 | 2 | 2 | 0 |  |  |
| writer | Studio | alone | 4 | 74 | False | 92875 | 81450 | 2745 | 2 | 2 | 0 |  |  |
| writer | Studio | skill | 1 | 546 | False | 1553587 | 1464945 | 26912 | 0 | 22 | 1 | True |  |
| writer | Studio | skill | 2a | 50 | True |  |  |  | 22 | 22 | 1 |  | True |
| writer | Studio | skill | 2b | 597 | False | 2053047 | 1933680 | 30529 | 22 | 38 | 2 | True | True |
| writer | Studio | skill | 3 | 483 | False | 2156928 | 2056390 | 23511 | 38 | 57 | 3 | True | True |
| writer | Studio | skill | 4 | 164 | False | 402082 | 375206 | 7774 | 57 | 57 | 3 | False | True |
| restricted | Print | alone | 1 | 61 | False | 137739 | 116616 | 2401 | 0 | 0 | 0 |  |  |
| restricted | Print | alone | 2a | 113 | False | 136962 | 123074 | 4050 | 0 | 0 | 0 |  |  |
| restricted | Print | alone | 2b | 82 | False | 155064 | 142835 | 3853 | 0 | 0 | 0 |  |  |
| restricted | Print | alone | 3 | 126 | False | 144383 | 127673 | 4118 | 0 | 0 | 0 |  |  |
| restricted | Print | alone | 4 | 91 | False | 131213 | 124417 | 4399 | 0 | 0 | 0 |  |  |
| restricted | Print | skill | 1 | 192 | False | 744299 | 695305 | 7820 | 0 | 0 | 0 | False |  |
| restricted | Print | skill | 2a | 170 | False | 697969 | 663999 | 6874 | 0 | 0 | 0 | False |  |
| restricted | Print | skill | 2b | 116 | False | 308976 | 286552 | 5447 | 0 | 0 | 0 | False |  |
| restricted | Print | skill | 3 | 241 | False | 621554 | 588761 | 10934 | 0 | 0 | 0 | False |  |
| restricted | Print | skill | 4 | 222 | False | 463063 | 423837 | 10108 | 0 | 0 | 0 | False |  |
| restricted | Studio | alone | 1 | 77 | False | 115857 | 94081 | 3508 | 0 | 0 | 0 |  |  |
| restricted | Studio | alone | 2a | 106 | False | 117012 | 106600 | 4315 | 0 | 0 | 0 |  |  |
| restricted | Studio | alone | 2b | 72 | False | 158469 | 145033 | 3271 | 0 | 0 | 0 |  |  |
| restricted | Studio | alone | 3 | 127 | False | 185325 | 175361 | 5102 | 0 | 0 | 0 |  |  |
| restricted | Studio | alone | 4 | 84 | False | 159757 | 152682 | 4034 | 0 | 0 | 0 |  |  |
| restricted | Studio | skill | 1 | 225 | False | 586736 | 556415 | 9564 | 0 | 0 | 0 | False |  |
| restricted | Studio | skill | 2a | 190 | False | 530964 | 500316 | 8572 | 0 | 0 | 0 | False |  |
| restricted | Studio | skill | 2b | 143 | False | 482043 | 453485 | 6714 | 0 | 0 | 0 | False |  |
| restricted | Studio | skill | 3 | 240 | False | 772880 | 721572 | 12001 | 0 | 0 | 0 | False |  |
| restricted | Studio | skill | 4 | 140 | False | 425254 | 393504 | 5898 | 0 | 0 | 0 | False |  |
| source-change | Nacre | alone | first | 93 | True |  |  |  | 0 | 2 | 0 |  |  |
| source-change | Nacre | alone | restart | 76 | False | 118982 | 108650 | 3293 | 2 | 2 | 0 |  |  |
| source-change | Nacre | skill | first | 154 | True |  |  |  | 0 | 11 | 1 |  |  |
| source-change | Nacre | skill | restart | 433 | False | 2099828 | 2012486 | 20295 | 11 | 30 | 1 | True | True |
