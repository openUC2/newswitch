import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import { resources } from "@/i18n/resources";
import { MoveControl } from "./MoveControl";

const stage = vi.hoisted(() => ({ notHomed: [] as string[] }));

const move = (name: string, along: string) => ({
  name,
  current: 0,
  unit: "µm",
  along,
  does: [],
});

vi.mock("@/apps/default/hooks/states/MoveState", () => ({
  useMoveState: () => ({ data: { not_homed: stage.notHomed } }),
}));
vi.mock("@/apps/default/hooks/locks", () => ({
  useMotionLock: () => ({ lockingTaskId: undefined }),
}));
vi.mock("@/apps/default/hooks/actions", () => ({
  MoveDefinition: {},
  MoveHomeDefinition: {},
}));
vi.mock("@/components/ActionButton", () => ({ ActionButton: () => null }));
vi.mock("@/lib/microscope/sample", () => ({ SampleSwitch: () => null }));
vi.mock("@/lib/microscope/values", () => ({
  useStage: () => ({
    x: [move("stage.x", "x")],
    y: [move("stage.y", "y")],
    focus: [],
    rest: [],
  }),
}));
vi.mock("../TaskDisplay", () => ({ ProgressDisplay: () => null }));
vi.mock("./VariableControl", () => ({ VariableControl: () => null }));

describe("MoveControl", () => {
  beforeAll(async () => {
    await i18n.use(initReactI18next).init({ lng: "en", resources });
  });
  afterEach(cleanup);

  it("warns of the moves the server says were not homed", () => {
    stage.notHomed = ["stage.x", "other_stage.x"];
    render(<MoveControl />);
    const warning = screen.getByRole("alert").textContent;
    expect(warning).toContain("stage.x: where they are");
    expect(warning).not.toContain("other_stage.x");
  });

  it("says nothing once they are, or where the server keeps it to itself", () => {
    stage.notHomed = [];
    render(<MoveControl />);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
