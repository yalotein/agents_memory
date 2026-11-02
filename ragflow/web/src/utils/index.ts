/*
 *  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
 *
 *  Licensed under the Apache License, Version 2.0 (the "License");
 *  you may not use this file except in compliance with the License.
 *  You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 *  Unless required by applicable law or agreed to in writing, software
 *  distributed under the License is distributed on an "AS IS" BASIS,
 *  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *  See the License for the specific language governing permissions and
 *  limitations under the License.
 */

/**
 * @param  {String}  url
 * @param  {Boolean} isNoCaseSensitive
 * @return {Object}
 */
// import numeral from 'numeral';

import { Base64 } from 'js-base64';
import JSEncrypt from 'jsencrypt';
import axios from 'axios';

import api from '@/utils/api';

export const getWidth = () => {
  return { width: window.innerWidth };
};
const getPasswordPublicKey = async () => {
  const response = await axios.get(api.passwordPublicKey, {
    headers: { 'Cache-Control': 'no-cache' },
  });
  const publicKey = response.data?.data?.public_key;
  if (typeof publicKey !== 'string' || !publicKey.includes('BEGIN PUBLIC KEY')) {
    throw new Error('Server returned an invalid password encryption key');
  }
  return publicKey;
};

export const rsaPsw = async (password: string): Promise<string> => {
  const pub = await getPasswordPublicKey();
  const encryptor = new JSEncrypt();

  encryptor.setPublicKey(pub);

  const encrypted = encryptor.encrypt(Base64.encode(password));
  if (!encrypted) {
    throw new Error('Failed to encrypt password with the server key');
  }
  return encrypted;
};

export default {
  getWidth,
  rsaPsw,
};

export const getFileExtension = (filename: string) =>
  filename.slice(filename.lastIndexOf('.') + 1).toLowerCase();
