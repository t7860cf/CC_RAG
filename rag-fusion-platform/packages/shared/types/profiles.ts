export interface ModelProfile {
  provider: string;
  model: string;
  endpoint?: string;
  dimensions?: number;
}

export interface ParserProfile {
  name: string;
  supports: string[];
  options?: Record<string, unknown>;
}
