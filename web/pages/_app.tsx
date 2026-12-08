import dynamic from "next/dynamic";
import type { AppProps } from "next/app";
import { useEffect, useState, type SetStateAction } from "react";
import type { ComposerDraft } from "@/lib/composer";
import "@/app/globals.css";
import "@/app/molspec.css";
import "@/app/account.css";

const Workspace = dynamic(
  () => import("@/components/workspace").then((module) => module.Workspace),
  {
    ssr: false,
    loading: () => (
      <main className="initial-loading" aria-busy="true">
        MindSpec<span>正在打开书生·析微分子研究空间…</span>
      </main>
    ),
  },
);

const emptyDraft: ComposerDraft = { text: "", attachments: [] };

export default function App({ Component, pageProps, router }: AppProps) {
  const home = router.pathname === "/";
  const [visitedChat, setVisitedChat] = useState(home);
  const [composer, setComposer] = useState<ComposerDraft>(emptyDraft);

  useEffect(() => {
    if (home) setVisitedChat(true);
  }, [home]);

  function updateComposer(value: SetStateAction<ComposerDraft>) {
    setComposer((previous) =>
      typeof value === "function" ? value(previous) : value,
    );
  }

  return (
    <>
      {(home || visitedChat) && (
        <div hidden={!home}>
          <Workspace composer={composer} setComposer={updateComposer} />
        </div>
      )}
      <Component {...pageProps} />
    </>
  );
}
