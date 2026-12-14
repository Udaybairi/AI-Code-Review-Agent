// CodeGuardian's pinned ESLint flat config. Passed explicitly with --config;
// configs and plugins inside submitted code are never loaded (doc 08 §3.1).
import globals from "globals";
import tseslint from "typescript-eslint";

const rules = {
  "no-eval": "error",
  "no-implied-eval": "error",
  "no-new-func": "error",
  "no-script-url": "error",
  "no-unsafe-finally": "error",
  "no-unreachable": "warn",
  "no-unused-vars": "warn",
  eqeqeq: ["warn", "smart"],
  "no-dupe-keys": "error",
  "no-self-compare": "error",
  "no-constant-condition": "warn",
  "no-cond-assign": "error",
  "no-unsafe-negation": "error",
  "use-isnan": "error",
  "valid-typeof": "error",
  "no-await-in-loop": "warn",
  "no-async-promise-executor": "error",
  "no-promise-executor-return": "warn",
  "no-fallthrough": "warn",
  "no-empty": "warn",
  "no-prototype-builtins": "warn",
  complexity: ["warn", 15],
  "max-depth": ["warn", 5],
};

export default [
  {
    files: ["**/*.js", "**/*.jsx", "**/*.mjs", "**/*.cjs"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser, ...globals.node },
    },
    rules,
  },
  {
    files: ["**/*.ts", "**/*.tsx"],
    languageOptions: {
      parser: tseslint.parser,
      ecmaVersion: "latest",
      sourceType: "module",
      parserOptions: { ecmaFeatures: { jsx: true } },
      globals: { ...globals.browser, ...globals.node },
    },
    plugins: { "@typescript-eslint": tseslint.plugin },
    rules: {
      ...rules,
      "no-unused-vars": "off",
      "@typescript-eslint/no-unused-vars": "warn",
    },
  },
];
