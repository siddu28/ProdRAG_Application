import {defineConfig} from "@playwright/test";
export default defineConfig({testDir:"./tests",workers:1,use:{channel:"chrome",baseURL:process.env.TEST_URL||"http://127.0.0.1:3000",viewport:{width:1380,height:840}}});
