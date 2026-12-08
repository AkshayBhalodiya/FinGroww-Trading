import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  transpilePackages: ["@fingroww/shared"],
  images: {
    unoptimized: true,
  },
};

export default nextConfig;
