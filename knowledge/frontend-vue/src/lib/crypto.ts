import { Base64 } from 'js-base64'
import JSEncrypt from 'jsencrypt'

/**
 * 标题: rsaEncryptPassword - 使用 RAGFlow 公钥加密登录/注册密码（Vue 迁移版）
 *
 * Input:
 *  - password (string, required, non-empty): 明文密码
 *
 * Output:
 *  - return (string): RSA 加密后的 Base64 文本
 *
 * Why:
 *  - RAGFlow 后端会对密码字段调用 decrypt()，要求前端按既定方式加密后提交。
 *  - 与 RAGFlow 官方 Web 前端加密方式保持一致，避免登录失败。
 *
 * References:
 *  - jsencrypt - https://www.npmjs.com/package/jsencrypt
 *  - js-base64 - https://www.npmjs.com/package/js-base64
 */
export function rsaEncryptPassword(password: string): string {
  const trimmed = (password ?? '').trim()
  if (!trimmed) throw new Error('Password is required')

  // Keep exactly same public key as official RAGFlow web frontend.
  const pub =
    '-----BEGIN PUBLIC KEY-----MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArq9XTUSeYr2+N1h3Afl/z8Dse/2yD0ZGrKwx+EEEcdsBLca9Ynmx3nIB5obmLlSfmskLpBo0UACBmB5rEjBp2Q2f3AG3Hjd4B+gNCG6BDaawuDlgANIhGnaTLrIqWrrcm4EMzJOnAOI1fgzJRsOOUEfaS318Eq9OVO3apEyCCt0lOQK6PuksduOjVxtltDav+guVAA068NrPYmRNabVKRNLJpL8w4D44sfth5RvZ3q9t+6RTArpEtc5sh5ChzvqPOzKGMXW83C95TxmXqpbK6olN4RevSfVjEAgCydH6HN6OhtOQEcnrU97r9H0iZOWwbw3pVrZiUkuRD1R56Wzs2wIDAQAB-----END PUBLIC KEY-----'

  const encryptor = new JSEncrypt()
  encryptor.setPublicKey(pub)

  const encrypted = encryptor.encrypt(Base64.encode(trimmed))
  if (!encrypted) throw new Error('Failed to encrypt password')
  return encrypted
}






