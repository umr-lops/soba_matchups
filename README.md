# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/umr-lops/soba_matchups/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                        |    Stmts |     Miss |   Cover |   Missing |
|-------------------------------------------- | -------: | -------: | ------: | --------: |
| src/soba\_matchups/\_\_init\_\_.py          |        1 |        0 |    100% |           |
| src/soba\_matchups/\_\_main\_\_.py          |        2 |        2 |      0% |       3-5 |
| src/soba\_matchups/adapters/\_\_init\_\_.py |        1 |        0 |    100% |           |
| src/soba\_matchups/adapters/alti.py         |      190 |       15 |     92% |225, 263, 273-274, 285-291, 332, 353, 372-373 |
| src/soba\_matchups/adapters/buoy.py         |      401 |       48 |     88% |203, 208, 214, 232, 247, 249, 261-262, 274, 285-286, 304, 357, 360, 385-386, 423, 437, 440, 444, 511, 579, 583, 607, 630, 632, 634-637, 647-650, 668-670, 683, 686, 698-699, 702, 705, 711, 717-718, 802, 808 |
| src/soba\_matchups/adapters/buoy\_waves.py  |      122 |        2 |     98% |  277, 283 |
| src/soba\_matchups/adapters/scat.py         |      102 |        6 |     94% |58, 61, 113, 132-133, 135 |
| src/soba\_matchups/adapters/swot.py         |       98 |        3 |     97% |120, 159, 180 |
| src/soba\_matchups/batch.py                 |       54 |        2 |     96% |     26-27 |
| src/soba\_matchups/cli.py                   |       45 |        0 |    100% |           |
| src/soba\_matchups/config.py                |      163 |        9 |     94% |120, 228, 266-267, 269, 271-272, 274, 314 |
| src/soba\_matchups/distance\_to\_coast.py   |       67 |        8 |     88% |34, 40, 75, 93-98 |
| src/soba\_matchups/output.py                |       90 |        7 |     92% |171, 180, 185, 196, 202, 210, 218 |
| src/soba\_matchups/pipeline.py              |      185 |       11 |     94% |202, 216, 352, 404, 407, 409, 412, 422-423, 497, 506 |
| src/soba\_matchups/rcm\_parquet.py          |      167 |       11 |     93% |84, 86, 95-96, 119, 123, 151, 241, 293, 295, 309 |
| src/soba\_matchups/sar\_angles.py           |      273 |       20 |     93% |115, 308-309, 311, 374, 376, 404-405, 480, 491-492, 508-511, 513-514, 528, 545-546 |
| src/soba\_matchups/sar\_metadata.py         |      337 |       44 |     87% |74, 79, 95, 104, 112-113, 118, 121, 124, 135, 139, 154, 162, 165, 180, 187, 193-194, 212, 224, 230, 249, 252, 265, 281, 286, 343, 349, 357, 360, 382, 387, 397, 399, 415, 503, 506, 512, 548, 555, 586, 625, 630-631 |
| src/soba\_matchups/sar\_parquet.py          |      367 |       22 |     94% |83, 123, 137, 141, 189, 198, 213, 217, 285, 301, 368, 442, 540, 544, 611-612, 620-622, 714, 718-719 |
| **TOTAL**                                   | **2665** |  **210** | **92%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/umr-lops/soba_matchups/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/umr-lops/soba_matchups/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/umr-lops/soba_matchups/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/umr-lops/soba_matchups/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fumr-lops%2Fsoba_matchups%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/umr-lops/soba_matchups/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.