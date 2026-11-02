import '@testing-library/jest-dom';
import React from 'react';

// jsdom has no CSS feature detection; unsupported browser features stay off.
if (typeof globalThis.CSS === 'undefined') {
  Object.assign(globalThis, { CSS: { supports: () => false } });
} else if (!globalThis.CSS.supports) {
  globalThis.CSS.supports = () => false;
}

// esbuild-jest compiles JSX with the classic runtime (React.createElement),
// while source files rely on the automatic runtime and never import React.
// Expose React globally so rendering components in tests works.
(globalThis as Record<string, unknown>).React = React;

// jsdom does not provide these, but react-router reads them at module scope
if (typeof globalThis.TextEncoder === 'undefined') {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { TextDecoder, TextEncoder } = require('node:util');
  Object.assign(globalThis, { TextDecoder, TextEncoder });
}

// React Router creates requests during import. Keep fetch itself mocked to
// prevent unit tests from contacting real services.
if (typeof globalThis.Request === 'undefined') {
  const { Request, Response, Headers } = require('node-fetch/lib/index.js');
  Object.assign(globalThis, { Request, Response, Headers });
}

if (typeof globalThis.TransformStream === 'undefined') {
  const { TransformStream, ReadableStream, WritableStream } = require('node:stream/web');
  Object.assign(globalThis, { TransformStream, ReadableStream, WritableStream });
}

if (!Blob.prototype.arrayBuffer) {
  Blob.prototype.arrayBuffer = function () {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = () => reject(reader.error);
      reader.readAsArrayBuffer(this);
    });
  };
}

// Vite's import.meta.glob is rewritten to this stub by jest-esbuild-transformer.cjs
(globalThis as Record<string, unknown>).jestImportMetaGlob = () => ({});

// jsdom does not expose fetch; some modules call it at import time and
// handle the rejection themselves (e.g. utils/backend-runtime.ts)
if (typeof globalThis.fetch === 'undefined') {
  (globalThis as Record<string, unknown>).fetch = () =>
    Promise.reject(new Error('fetch is not available in tests'));
}
