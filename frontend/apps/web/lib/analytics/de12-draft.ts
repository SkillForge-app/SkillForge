export type AnalyticsPlatform = "claude_code" | "codex" | "chatgpt" | "generic";

type FrontendEventCommand<EventName extends string, Properties> = {
  event_name: EventName;
  platform: AnalyticsPlatform;
  properties: Properties;
};

type RequestProperties = { request_id: string };

export type SkillPackageDownloadedCommand = FrontendEventCommand<
  "skill_package_downloaded",
  RequestProperties
>;
export type SkillRatedCommand = FrontendEventCommand<
  "skill_rated",
  RequestProperties & { rating: 1 | 2 | 3 | 4 | 5 }
>;

export type De12FrontendEventCommand = SkillPackageDownloadedCommand | SkillRatedCommand;

export type DraftEventInput = {
  request_id: string;
  platform: AnalyticsPlatform;
};

function isUuid(value: string) {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}

function isRating(value: number): value is SkillRatedCommand["properties"]["rating"] {
  return Number.isInteger(value) && value >= 1 && value <= 5;
}

function validateRequestId(requestId: string) {
  if (!isUuid(requestId)) {
    throw new TypeError("request_id must be a UUID");
  }
}

export function createSkillPackageDownloadedCommand(
  input: DraftEventInput,
): SkillPackageDownloadedCommand {
  validateRequestId(input.request_id);

  return {
    event_name: "skill_package_downloaded",
    platform: input.platform,
    properties: { request_id: input.request_id },
  };
}

export function createSkillRatedCommand(
  input: DraftEventInput & { rating: number },
): SkillRatedCommand {
  validateRequestId(input.request_id);
  if (!isRating(input.rating)) {
    throw new RangeError("rating must be an integer from 1 to 5");
  }

  return {
    event_name: "skill_rated",
    platform: input.platform,
    properties: {
      request_id: input.request_id,
      rating: input.rating,
    },
  };
}

