import { requestJson } from "./client";

export type CapabilityRecord = {
  status?: string;
  state?: string;
  available?: boolean;
  message?: string;
  detail?: string;
  version?: string;
  endpoint?: string;
};

export type CapabilitiesResponse = Record<string, CapabilityRecord>;

export function getCapabilities() {
  return requestJson<CapabilitiesResponse>("/v1/capabilities");
}
