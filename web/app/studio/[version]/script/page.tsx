import { Suspense } from "react";

import { ScriptReview } from "@/components/studio/script";

export default async function Page({
  params,
}: {
  params: Promise<{ version: string }>;
}) {
  const { version } = await params;
  return (
    <Suspense>
      <ScriptReview version={version} />
    </Suspense>
  );
}
