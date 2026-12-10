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
} as const;
