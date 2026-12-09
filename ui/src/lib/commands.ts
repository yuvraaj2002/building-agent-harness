/** Shared command catalog for composer suggestions and application dispatch. */
export const SLASH_COMMANDS = [
  { name: "/context", description: "View this session’s context usage and capacity" },
] as const;

export type SlashCommandName = (typeof SLASH_COMMANDS)[number]["name"];
