export const profiles = {
  title: "Mikroskopprofile",
  description:
    "YAML-Konfigurationen auf diesem Mikroskop speichern und auswählen. Sie bleiben offline verfügbar.",
  upload: "YAML hochladen",
  default: "Startkonfiguration",
  active: "Aktiv",
  activate: "Aktivieren",
  rename: "Umbenennen",
  name: "Profilname",
  tooLarge: "Die YAML-Datei darf höchstens 1 MiB groß sein.",
  restarting:
    "Das Mikroskop startet. Die Verbindung wird automatisch wiederhergestellt.",
  unavailable: "Profilverwaltung nicht erreichbar.",
  failed:
    "„{{name}}“ konnte nicht aktiviert werden. Die zuletzt bestätigte Konfiguration wurde wieder ausgewählt.",
  activateTitle: "„{{name}}“ aktivieren?",
  activateDescription:
    "Der Mikroskopdienst startet neu. Beende vorher laufende Aufnahmen und Bewegungen.",
  renameTitle: "„{{name}}“ umbenennen",
  renameDescription: "Gib einen Namen für das Profil ein.",
  deleteTitle: "„{{name}}“ löschen?",
  deleteDescription:
    "Die gespeicherte YAML-Datei und ihre Laufzeitdaten werden von diesem Mikroskop gelöscht.",
  viewYaml: "YAML ansehen",
  yamlDescription: "Gespeicherte YAML-Konfiguration",
  yamlError: "YAML konnte nicht geladen werden.",
  onlineTitle: "Online-Profile",
  onlineUpload: "YAML ins Konto hochladen",
  onlineConnect: "Online-Profile verbinden",
  onlineLinkFirst:
    "Verknüpfe dein openUC2-Konto im Kontomenü, um auf deine Profile zuzugreifen.",
  onlineDisabled: "Online-Profile sind auf diesem Mikroskop deaktiviert.",
  onlineUnavailable: "Online-Profile sind nicht erreichbar.",
  onlineConnectFailed:
    "Der Zugriff auf die Profile des verknüpften openUC2-Kontos ist fehlgeschlagen.",
  onlineEmpty: "In deinem Konto sind noch keine Profile gespeichert.",
  saveLocal: "Auf diesem Mikroskop speichern",
  saveActivate: "Speichern und aktivieren",
  savedLocally: "„{{name}}“ ist auf diesem Mikroskop gespeichert.",
  onlineDeleteHint:
    "Dieses Profil aus deinem openUC2-Konto löschen? Heruntergeladene Kopien bleiben auf den Mikroskopen verfügbar.",
} as const;
