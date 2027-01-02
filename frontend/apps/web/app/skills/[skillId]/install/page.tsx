import { Suspense } from "react";
import Translated from "@/components/translated";
import InstallPage from "./install-page";

type InstallRouteProps = {
  params: Promise<{ skillId: string }>;
};

export default function InstallRoute(props: InstallRouteProps) {
  return (
    <Suspense fallback={<InstallFallback />}>
      <ResolvedInstallRoute {...props} />
    </Suspense>
  );
}

async function ResolvedInstallRoute({ params }: InstallRouteProps) {
  const { skillId } = await params;
  return <InstallPage skillId={skillId} />;
}

function InstallFallback() {
  return (
    <main className="skill-install-page">
      <div className="skill-install-loading" role="status" aria-live="polite">
        <Translated k="install.loadingFallback" />
      </div>
    </main>
  );
}
