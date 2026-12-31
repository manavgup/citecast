import { Episodes } from "@/components/episodes";
import { SignedIn } from "@/components/signed-in";

export default function Home() {
  return (
    <SignedIn>
      <Episodes />
    </SignedIn>
  );
}
