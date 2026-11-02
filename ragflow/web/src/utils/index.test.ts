jest.mock('axios', () => ({
  __esModule: true,
  default: { get: jest.fn() },
}));

import { constants, generateKeyPairSync, privateDecrypt } from 'crypto';
import axios from 'axios';

import { rsaPsw } from './index';

describe('rsaPsw', () => {
  it('fetches the deployment public key before encrypting the password', async () => {
    const { privateKey, publicKey } = generateKeyPairSync('rsa', {
      modulusLength: 2048,
      publicKeyEncoding: { type: 'spki', format: 'pem' },
      privateKeyEncoding: { type: 'pkcs8', format: 'pem' },
    });
    (axios.get as jest.Mock).mockResolvedValue({
      data: { data: { public_key: publicKey } },
    });

    const encrypted = await rsaPsw('test-password');

    expect(axios.get).toHaveBeenCalledWith(
      '/api/v1/auth/public-key',
      expect.objectContaining({ headers: { 'Cache-Control': 'no-cache' } }),
    );
    const decoded = privateDecrypt(
      { key: privateKey, padding: constants.RSA_PKCS1_PADDING },
      Buffer.from(encrypted, 'base64'),
    );
    expect(decoded.toString('utf8')).toBe('dGVzdC1wYXNzd29yZA==');
  });
});
