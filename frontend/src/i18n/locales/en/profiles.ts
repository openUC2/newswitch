export const profiles = {
  title: "Microscope profiles",
  description:
    "Store and select YAML configurations on this microscope. They remain available offline.",
  upload: "Upload YAML",
  default: "Startup configuration",
  active: "Active",
  activate: "Activate",
  rename: "Rename",
  name: "Profile name",
  tooLarge: "The YAML file must be 1 MiB or smaller.",
  restarting:
    "The microscope is starting. This page will reconnect automatically.",
  unavailable: "Profile management is unavailable.",
  failed:
    "“{{name}}” could not be activated. The last confirmed configuration was selected again.",
  activateTitle: "Activate “{{name}}”?",
  activateDescription:
    "The microscope service will restart. Finish any recordings and movements first.",
  renameTitle: "Rename “{{name}}”",
  renameDescription: "Enter a name for this profile.",
  deleteTitle: "Delete “{{name}}”?",
  deleteDescription:
    "The stored YAML and its runtime files will be removed from this microscope.",
} as const;
