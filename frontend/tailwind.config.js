/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,jsx}", "./public/index.html"],
  theme: {
    extend: {
      borderRadius: { sm: "0", md: "2px", lg: "4px" }, // square corners, as in the mark
      colors: { brand: { red: "#E3161C" } }, // the red of the SA mark
    },
  },
  plugins: [require("tailwindcss-animate")],
};
