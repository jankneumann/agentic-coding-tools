# Design: example-parser

### D1: One module

All callers import `src/parser.py`.

### D2: Comments are stripped before tokenising

The tokenizer never sees comment text.
