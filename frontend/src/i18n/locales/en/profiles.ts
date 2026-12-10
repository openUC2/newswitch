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
  viewYaml: "View YAML",
  yamlDescription: "Saved YAML configuration",
  yamlError: "Could not load YAML.",
  onlineTitle: "Online profiles",
  onlineUpload: "Upload YAML to account",
  onlineConnect: "Connect to online profiles",
  onlineLinkFirst:
    "Link your openUC2 account in the account menu to access its profiles.",
  onlineDisabled: "Online profiles are disabled on this instrument.",
  onlineUnavailable: "Online profiles are unavailable.",
  onlineConnectFailed:
    "Could not authorize the linked openUC2 account for profiles.",
  onlineEmpty: "Your account has no saved profiles yet.",
  saveLocal: "Save on this microscope",
  saveActivate: "Save and activate",
  savedLocally: "“{{name}}” is saved on this microscope.",
  onlineDeleteHint:
    "Delete this profile from your openUC2 account? Downloaded copies remain on each microscope.",
} as const;
