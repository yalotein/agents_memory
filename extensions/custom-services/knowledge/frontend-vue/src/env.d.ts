/// <reference types="vite/client" />

/**
 * 标题: env.d.ts - Vue/Vite 类型声明入口（迁移期最小 shims）
 *
 * Why:
 *  - TypeScript 默认不认识 `.vue` 单文件组件模块，也可能缺少部分第三方库的类型声明。
 *  - 迁移期先用最小声明保证构建/IDE 可用，后续可按需替换为更严格的类型包。
 */

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, unknown>, Record<string, unknown>, any>
  export default component
}

declare module 'jsencrypt' {
  const JSEncrypt: any
  export default JSEncrypt
}

declare module 'js-base64' {
  export const Base64: {
    encode(input: string): string
    decode(input: string): string
  }
}






