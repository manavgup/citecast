import { Listen } from "@/components/listen";
import { SignedIn } from "@/components/signed-in";

export default async function Page({
  params,
}: {
  params: Promise<{ version: string }>;
}) {
  const { version } = await params;
  return (
    <SignedIn>
      <Listen version={version} />
    </SignedIn>
  );
}
