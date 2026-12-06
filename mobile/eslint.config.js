// Lint cho app Expo theo hướng dẫn SDK 57: https://docs.expo.dev/guides/using-eslint/
const { defineConfig, globalIgnores } = require("eslint/config");
const expoConfig = require("eslint-config-expo/flat");

module.exports = defineConfig([
  globalIgnores(["dist/*", ".expo/*", "web-build/*"]),
  expoConfig,
  {
    // Quy tắc kiểu React Compiler (eslint-plugin-react-hooks 7) bắt ref đọc trong lúc render
    // (SignaturePad, MapPicker) và setState trong useEffect. Viết lại các component này khi chưa có
    // test và chưa thử trên điện thoại thật là rủi ro đổi hành vi, nên tạm để mức cảnh báo như web
    // (frontend/eslint.config.mjs). Số cảnh báo bị chặn bằng --max-warnings, chỉ được giảm.
    rules: {
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/refs": "warn",
    },
  },
]);
