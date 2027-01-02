import { Suspense } from "react";
import Translated from "@/components/translated";
import SkillPackagePreview from "./preview-page";

type PreviewRouteProps = {
  params: Promise<{ skillId: string }>;
};

export default function PreviewRoute(props: PreviewRouteProps) {
  return (
    <Suspense fallback={<PreviewFallback />}>
      <ResolvedPreviewRoute {...props} />
    </Suspense>
  );
}

async function ResolvedPreviewRoute({ params }: PreviewRouteProps) {
  const { skillId } = await params;
  return <SkillPackagePreview skillId={skillId} />;
}

function PreviewFallback() {
  return (
    <main className="package-preview-page">
      <div className="package-preview-loading" role="status" aria-live="polite">
        <Translated k="preview.loadingFallback" />
      </div>
    </main>
  );
}
