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
infra - Cross-cutting utilities that can be used by any module.

This package contains pure utility functions extracted from api/utils
that should not have dependencies on the HTTP layer.

Modules:
- timing: Timeout decorators and utilities
- paths: Project path helpers
- ids: UUID generation utilities
- hashes: String hashing utilities
"""

from .timing import timeout
from .paths import get_project_base_directory
from .ids import get_uuid
from .hashes import hash_str2int

__all__ = [
    "timeout",
    "get_project_base_directory",
    "get_uuid",
    "hash_str2int",
]
