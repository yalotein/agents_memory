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
#

import logging
import sys


def python_version_validation():
    # Check python version
    required_python_version = (3, 10)
    if sys.version_info < required_python_version:
        logging.info(
            f"Required Python: >= {required_python_version[0]}.{required_python_version[1]}. Current Python version: {sys.version_info[0]}.{sys.version_info[1]}."
        )
        sys.exit(1)
    else:
        logging.info(f"Python version: {sys.version_info[0]}.{sys.version_info[1]}")


python_version_validation()


# Download nltk data
def download_nltk_data():
    import nltk
    import os
    
    # Check if NLTK data already exists
    nltk_data_dir = os.environ.get('NLTK_DATA', './nltk_data')
    if not os.path.isabs(nltk_data_dir):
        # If relative path, make it absolute relative to project base
        from api.utils.file_utils import get_project_base_directory
        nltk_data_dir = os.path.join(get_project_base_directory(), nltk_data_dir)
    
    # Check if data already exists
    wordnet_path = os.path.join(nltk_data_dir, 'corpora', 'wordnet')
    punkt_tab_path = os.path.join(nltk_data_dir, 'tokenizers', 'punkt_tab')
    
    wordnet_exists = os.path.exists(wordnet_path)
    punkt_tab_exists = os.path.exists(punkt_tab_path)
    
    if wordnet_exists and punkt_tab_exists:
        logging.info("NLTK data already exists, skipping download.")
        return
    
    # Only download missing data
    if not wordnet_exists:
        nltk.download('wordnet', halt_on_error=False, quiet=True)
    if not punkt_tab_exists:
        nltk.download('punkt_tab', halt_on_error=False, quiet=True)


try:
    from multiprocessing import Pool
    pool = Pool(processes=1)
    thread = pool.apply_async(download_nltk_data)
    binary = thread.get(timeout=60)
except Exception as e:
    logging.warning(f"Downloading NLTK data failure: {e}")
    print('\x1b[6;37;41m WARNING \x1b[0m' + "Downloading NLTK data failure.", flush=True)
