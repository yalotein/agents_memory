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
ID generation utilities.

Extracted from api/utils/__init__.py for cross-module use.
"""

import uuid


def get_uuid():
    """
    Generate a unique identifier using UUID1.
    
    Returns:
        Hexadecimal string representation of UUID1
    """
    return uuid.uuid1().hex
