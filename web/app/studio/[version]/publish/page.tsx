import { Publish } from "@/components/studio/publish";

export default async function Page({
  params,
}: {
  params: Promise<{ version: string }>;
}) {
  const { version } = await params;
  return <Publish version={version} />;
}
