import type { NextConfig } from "next";
const config: NextConfig = {
  ...(process.env.SYNAPTRA_STANDALONE === "1" ? {output:"standalone" as const} : {}),
  devIndicators: false,
  poweredByHeader: false,
  experimental: { cpus: 2 },
  async headers() {
    return [{source: "/:path((?!google-button$).*)", headers: [
      {key: "X-Frame-Options", value: "DENY"},
      {key: "X-Content-Type-Options", value: "nosniff"},
      {key: "Referrer-Policy", value: "no-referrer"}
    ]},{source:"/google-button",headers:[
      {key:"X-Frame-Options",value:"SAMEORIGIN"},
      {key:"Content-Security-Policy",value:"frame-ancestors 'self'"},
      {key:"X-Content-Type-Options",value:"nosniff"},
      {key:"Referrer-Policy",value:"strict-origin-when-cross-origin"}
    ]}];
  }
};
export default config;
