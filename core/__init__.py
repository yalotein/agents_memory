#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.

"""
core - Neutral core types and enums for cross-module use.

This package contains shared types and enums that should not have
dependencies on the HTTP or database layers.

Modules:
- enums: Shared enumeration types (LLMType, ParserType, etc.)
"""

from .enums import LLMType, ParserType

__all__ = [
    "LLMType",
    "ParserType",
]
