// Copy ONNX Runtime's WebAssembly files next to the app so the detector loads them from our own origin.
import { copyFileSync, mkdirSync } from "node:fs";
const src = "node_modules/onnxruntime-web/dist/";
mkdirSync("public/ort", { recursive: true });
for (const f of ["ort-wasm-simd-threaded.wasm", "ort-wasm-simd-threaded.mjs"]) copyFileSync(src + f, "public/ort/" + f);
console.log("copied onnxruntime-web wasm to public/ort");
