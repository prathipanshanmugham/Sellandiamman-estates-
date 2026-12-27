// Small changes to Create React App: strict rules for hooks, and the preview's own data source.
const path = require("path");

module.exports = {
  eslint: { configure: { extends: ["plugin:react-hooks/recommended"], rules: { "react-hooks/rules-of-hooks": "error", "react-hooks/exhaustive-deps": "warn" } } },
  webpack: {
    // The hosted preview (REACT_APP_DEMO=true) shows recorded sample data; the live app gets an empty stand-in.
    alias: { "@demo": path.resolve(__dirname, process.env.REACT_APP_DEMO === "true" ? "src/demo/index.js" : "src/demo-stub.js") },
  },
};
