import raw from "./sources.json";
import { guardContent, type SourcesContent } from "../lib/sources";

export const SOURCES = guardContent(raw as unknown as SourcesContent);
