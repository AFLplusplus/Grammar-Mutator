#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
"""The grammar tools.

The code generators of a JSON or .g4 grammar, the check of a JSON grammar,
the tree file format, and the converter of Nautilus grammars. The fetch
module gets the sample .g4 grammars that the repository does not hold. The
alternatives module lists the keys of a weight file. The afl_dict module
writes the AFL++ dictionary of a grammar.
"""
