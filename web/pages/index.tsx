import Head from "next/head";
import { assetUrl } from "@/lib/base-path";

export default function Home() {
  return (
    <>
      <Head>
        <title>书生·析微 · MindSpec — 分子波谱研究空间</title>
        <meta
          name="description"
          content="画下分子结构、上传光谱，与书生·析微（MindSpec）智能体一起探索 NMR、IR、Raman 与 MS/MS 分子波谱。"
        />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <link
          rel="icon"
          href={assetUrl("/molspec-mark.svg")}
          type="image/svg+xml"
        />
      </Head>
    </>
  );
}
