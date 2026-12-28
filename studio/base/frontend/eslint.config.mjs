import ts from 'typescript-eslint'
export default [{
  files: ['src/**/*.{ts,tsx,js,jsx}'],
  languageOptions: { parser: ts.parser },
  rules: {
    'no-debugger': 'error', 'no-dupe-keys': 'error', 'no-unreachable': 'error',
    'no-constant-binary-expression': 'error', 'no-duplicate-case': 'error', 'no-fallthrough': 'error'
  }
}]
