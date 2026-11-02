// Jest transformer wrapping esbuild with the same options esbuild-jest was
// configured with, plus `define: { 'import.meta.env': '{}' }` — esbuild-jest@0.5
// does not forward esbuild's `define` option, and source files read Vite's
// import.meta.env at module scope, which crashes under jest's cjs runtime.
// Files containing jest.mock still go through esbuild-jest for its babel-based
// mock hoisting.
const path = require('node:path');
const esbuild = require('esbuild');
const esbuildJest = require('esbuild-jest');

const esbuildJestTransformer = esbuildJest.createTransformer({
  sourcemap: true,
  loaders: { '.ts': 'tsx' },
});

const supportedLoaders = ['js', 'jsx', 'ts', 'tsx', 'json'];

module.exports = {
  createTransformer() {
    return {
      process(content, filename, config, opts) {
        if (content.indexOf('ock(') >= 0) {
          // Babel's mock hoister cannot rewrite imported bindings that are
          // still referenced in TypeScript annotations. Erase types before
          // hoisting, while retaining ESM imports and the original source map.
          const stripped = esbuild.transformSync(content, {
            loader: path.extname(filename) === '.ts' ? 'ts' : 'tsx',
            format: 'esm',
            jsx: 'preserve',
            target: 'es2018',
            sourcemap: 'inline',
            sourcefile: filename,
            define: {
              'import.meta.env': '{}',
              'import.meta.glob': 'jestImportMetaGlob',
            },
          });
          return esbuildJestTransformer.process(stripped.code, filename, config, opts);
        }
        const ext = path.extname(filename).slice(1);
        const loader = ext === 'ts' ? 'tsx' : supportedLoaders.includes(ext) ? ext : 'text';
        const result = esbuild.transformSync(content, {
          loader,
          format: 'cjs',
          target: 'es2018',
          sourcemap: true,
          sourcesContent: false,
          sourcefile: filename,
          define: {
            'import.meta.env': '{}',
            // Vite's glob import; jestImportMetaGlob is set in jest-setup.ts
            'import.meta.glob': 'jestImportMetaGlob',
          },
        });
        return { code: result.code, map: JSON.parse(result.map) };
      },
    };
  },
};
