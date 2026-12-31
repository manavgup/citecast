import { Making } from "@/components/studio/making";

export default async function Page({
  params,
}: {
  params: Promise<{ version: string }>;
}) {
  const { version } = await params;
  return <Making version={version} />;
}
