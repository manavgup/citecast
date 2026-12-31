import next from "eslint-config-next/core-web-vitals";
import typescript from "eslint-config-next/typescript";

const config = [
  { ignores: [".next/**", "next-env.d.ts"] },
  ...next,
  ...typescript,
  {
    files: ["**/*.test.*"],
    rules: {
      // A test that is expected to fail is reported as a pass, so it would count as proof.
      "no-restricted-properties": [
        "error",
        { property: "fails", message: "Fix or remove it." },
      ],
    },
  },
];

export default config;
