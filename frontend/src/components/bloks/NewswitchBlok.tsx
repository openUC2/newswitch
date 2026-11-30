import { useCallback, useEffect, useMemo } from "react";
import { toast } from "sonner";
import { z } from "zod";
import { useShallow } from "zustand/react/shallow";
import { appDefinition } from "@/apps/default/app";
import { authFetch } from "@/lib/auth/authFetch";
import { useBackendUi } from "@/lib/blok/backendUi";
import type { BlokAsset, BlokAssetHost } from "@arkitektio/bsx/renderer/assets";
import { BlokAssetHostProvider } from "@arkitektio/bsx/renderer/assets";
import {
  BlokSceneHostProvider,
  type BlokSceneHost,
} from "@arkitektio/bsx/renderer/bloks/scene/index";
import { selectAppIsLive, useAppStateStore } from "@/lib/arkitekt/app-state";
import {
  getBlockingLock,
  useLockStore,
  useLockStoreApi,
} from "@/lib/arkitekt/locks/store";
import type { StateDefinition } from "@/lib/arkitekt/state";
import { useStateContext } from "@/lib/arkitekt/state/state-context";
import { useGlobalStateStore } from "@/lib/arkitekt/state/store";
import { useTaskContext } from "@/lib/arkitekt/task/task-context";
import type { ActionDefinition } from "@/lib/arkitekt/task/types";
import type { Task } from "@/lib/arkitekt/transport/types";
import {
  SELF_DEPENDENCY,
  actionArgOrder,
  blokModel,
  blokRoots,
  foreignDependencyKeys,
  mapActionArguments,
  mergeLiveState,
  selfStateKeys,
  statesByKey,
  taskUpdateOf,
  type NewswitchBlokDeclaration,
} from "@/lib/blok/newswitch";
import BlokRenderer from "@arkitektio/bsx/renderer/BlokRenderer";
import { newswitchBlokCatalog } from "@/lib/blok/microscope/catalog";
import {
  lockedActionKey,
  type BlokDispatchActionHandler,
  type BlokRefuseActionHandler,
} from "@arkitektio/bsx/renderer/runtime/index";

const APP_KEY = appDefinition.key;

const ACTIONS_BY_NAME = new Map<string, ActionDefinition<unknown, unknown>>(
  Object.values(appDefinition.actions).map(
    (definition) =>
      [
        definition.name,
        definition as ActionDefinition<unknown, unknown>,
      ] as const,
  ),
);

/** By the key a blok demands a state by (`detector`), as `ACTIONS_BY_NAME` by name. */
const STATE_DEFINITIONS = statesByKey(
  appDefinition.states as Record<
    string,
    StateDefinition<Record<string, unknown>, string>
  >,
);

const TERMINAL: ReadonlySet<Task["status"]> = new Set([
  "completed",
  "failed",
  "cancelled",
  "interrupted",
]);

const REPLAY_REASON = "Replay mode: actions are paused";

type NewswitchBlokProps = Omit<
  React.ComponentProps<typeof BlokRenderer>,
  | "uiComponents"
  | "initialState"
  | "dispatchAction"
  | "refuseAction"
  | "unavailableDependencies"
  | "children"
> & {
  /** The blok, as the backend serves it (`useBackendUi`). */
  blok: NewswitchBlokDeclaration;
};

/**
 * A blok the newswitch backend declares, drawn against the live app.
 *
 * - `self.<State>` reads the app's live state of that name (the blok's demo
 *   stands in until it has loaded).
 * - `self.<action>(...)` assigns the app's action of that name as a task.
 * - Pure function calls go through the vocabulary's functions (blok language v2).
 */
export function NewswitchBlok({ blok, ...rendererProps }: NewswitchBlokProps) {
  const blokKey = blok.key;

  // The served source, parsed; one that does not parse is shown, not thrown.
  const parsed = useMemo((): { roots: unknown[]; error: string | null } => {
    try {
      return { roots: blokRoots(blok), error: null };
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      console.error(`Blok ${blok.key}: ${message}`);
      return { roots: [], error: message };
    }
  }, [blok]);
  const roots = parsed.roots;

  // --- State reads -------------------------------------------------------
  const stateKeys = useMemo(() => selfStateKeys(blok), [blok]);
  const live = useGlobalStateStore(
    APP_KEY,
    useShallow((store) =>
      Object.fromEntries(stateKeys.map((key) => [key, store.states[key]])),
    ),
  );

  const stateContext = useStateContext();
  useEffect(() => {
    for (const key of stateKeys) {
      const definition = STATE_DEFINITIONS.get(key);
      if (definition) void stateContext.ensureState(definition);
    }
  }, [stateContext, stateKeys]);

  const model = useMemo(() => blokModel(blok, roots), [blok, roots]);
  const initialState = useMemo(
    () => mergeLiveState(model, live),
    [model, live],
  );

  // --- Availability ------------------------------------------------------
  const isLive = useAppStateStore(APP_KEY, selectAppIsLive);
  const unavailableDependencies = useMemo(() => {
    const unavailable = new Map<string, string>();
    if (!isLive) unavailable.set(SELF_DEPENDENCY, REPLAY_REASON);
    for (const key of foreignDependencyKeys(blok)) {
      unavailable.set(
        key,
        `"${key}" is not served here: newswitch only provides its own (self) actions`,
      );
    }
    for (const key of stateKeys) {
      if (!STATE_DEFINITIONS.has(key)) {
        unavailable.set(
          SELF_DEPENDENCY,
          `This app has no state "${key}" (is the frontend out of date?)`,
        );
      }
    }
    return unavailable;
  }, [blok, isLive, stateKeys]);

  // --- Locks: the blok's actions a held lock keeps from running now -------
  const locks = useLockStore(APP_KEY, (state) => state.locks);
  const lockedActions = useMemo(() => {
    const locked = new Map<string, string>();
    for (const dependency of blok.dependencies ?? []) {
      if (dependency.key !== SELF_DEPENDENCY) continue;
      for (const action of dependency.actionDependencies ?? []) {
        const operation = action.demand?.key ?? action.key;
        const definition = ACTIONS_BY_NAME.get(operation);
        if (!definition) continue;
        const { lockKey, lockingTaskId } = getBlockingLock(
          locks,
          definition.lockKeys,
        );
        if (lockKey) {
          locked.set(
            lockedActionKey(SELF_DEPENDENCY, operation),
            `${lockKey} is held by task ${lockingTaskId}`,
          );
        }
      }
    }
    return locked;
  }, [blok, locks]);

  const refuseAction = useCallback<BlokRefuseActionHandler>(() => {
    if (isLive) return false;
    toast.info(REPLAY_REASON, { id: "blok-replay-paused" });
    return true;
  }, [isLive]);

  // --- Action dispatch ---------------------------------------------------
  const taskApi = useTaskContext();
  const lockStoreApi = useLockStoreApi(APP_KEY);

  const dispatchAction = useCallback<BlokDispatchActionHandler>(
    (action, _component, observe) => {
      const fail = (error: string) => {
        console.error(`Blok ${blokKey}: ${error}`);
        toast.error(error);
        observe?.({ end: "failed", error });
      };

      if (action.dependency !== SELF_DEPENDENCY) {
        return fail(
          `Dependency "${action.dependency}" is not served by newswitch.`,
        );
      }
      const definition = ACTIONS_BY_NAME.get(action.operation);
      if (!definition) {
        return fail(`This app has no action "${action.operation}".`);
      }

      const mapped = mapActionArguments(
        action.arguments,
        actionArgOrder(blok, definition.name, definition.argsSchema),
      );
      if (!mapped.ok) {
        return fail(`${definition.name}: ${mapped.error}`);
      }

      // As `useAction` does: parse (applies defaults), then encode to the wire
      // form (wraps union members in their `{ __use, __value }` envelope).
      const parsed = definition.argsSchema.safeParse(mapped.args);
      if (!parsed.success) {
        return fail(
          `${definition.name}: invalid arguments: ${z.prettifyError(parsed.error)}`,
        );
      }
      const encoded = z.safeEncode(definition.argsSchema, parsed.data);
      if (!encoded.success) {
        return fail(`${definition.name}: ${z.prettifyError(encoded.error)}`);
      }

      const { lockKey, lockingTaskId } = getBlockingLock(
        lockStoreApi.getState().locks,
        definition.lockKeys,
      );
      if (lockKey) {
        return fail(
          `${definition.name} is locked by task ${lockingTaskId} (lock: ${lockKey}).`,
        );
      }

      const reference = taskApi.createReference();
      return new Promise<void>((resolve) => {
        let settled = false;
        // Filled in once subscribed; an update may arrive before that.
        const subscription: { stop?: () => void } = {};
        const settle = () => {
          if (settled) return;
          settled = true;
          subscription.stop?.();
          resolve();
        };

        // Subscribed before the assign so no early update is missed.
        subscription.stop = taskApi.subscribeToTask(
          reference,
          APP_KEY,
          (task) => {
            observe?.(taskUpdateOf(task));
            if (TERMINAL.has(task.status)) settle();
          },
        );
        if (settled) subscription.stop();

        taskApi
          .assign(APP_KEY, definition.name, encoded.data, { reference })
          .catch((error: unknown) => {
            fail(
              `${definition.name} failed: ${error instanceof Error ? error.message : String(error)}`,
            );
            settle();
          });
      });
    },
    [blok, blokKey, lockStoreApi, taskApi],
  );

  if (parsed.error) {
    return (
      <div className="m-4 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
        The blok {blokKey} does not parse: {parsed.error}
      </div>
    );
  }

  return (
    <NewswitchHosts>
      {/* For the blok's `past:` / `live:` variants: whether it shows the past (replay). */}
      <div className="contents" data-blok-time={isLive ? "live" : "past"}>
        <BlokRenderer
          // A different blok starts from a fresh runtime: nothing it wrote carries over.
          key={blokKey}
          surfaceId={`newswitch-${blokKey}`}
          // A superset of the standard catalog: the microscope's components too.
          catalog={newswitchBlokCatalog}
          {...rendererProps}
          uiComponents={roots}
          initialState={initialState}
          dispatchAction={dispatchAction}
          refuseAction={refuseAction}
          unavailableDependencies={unavailableDependencies}
          lockedActions={lockedActions}
        />
      </div>
    </NewswitchHosts>
  );
}

const loadingAsset: BlokAsset = { status: "loading" };

/**
 * The backend's assets, for a blok's `self.assets.<name>`: listed by `/schemas/assets`
 * (with the hash a model is checked against) and served at `/assets/<name>`.
 */
const assetHost: BlokAssetHost = {
  useAsset: (dependency, name) => {
    const ui = useBackendUi();
    const asset = ui.status === "ready" ? ui.assets[name] : undefined;
    const apiEndpoint = ui.status === "ready" ? ui.apiEndpoint : "";
    return useMemo<BlokAsset>(() => {
      if (dependency !== SELF_DEPENDENCY) {
        return {
          status: "unknown",
          reason: `"${dependency}" is not served here: newswitch only has its own (self) assets`,
        };
      }
      if (ui.status === "loading") return loadingAsset;
      if (!asset) {
        return {
          status: "unknown",
          reason: `The backend has no asset "${name}"`,
        };
      }
      return {
        status: "ready",
        ref: asset.ref,
        kind: asset.kind,
        load: async () => {
          // Behind newswitch's auth, like every route but the schemas.
          const response = await authFetch(
            `${apiEndpoint}/assets/${encodeURIComponent(name)}`,
          );
          if (!response.ok) {
            throw new Error(`Asset "${name}": ${response.status}`);
          }
          return new Uint8Array(await response.arrayBuffer());
        },
      };
    }, [apiEndpoint, asset, dependency, name, ui.status]);
  },
};

/** Opens another of the backend's bloks by name, for a scene's `OnClick open=`. */
function useSceneHost(): BlokSceneHost {
  const ui = useBackendUi();
  return useMemo<BlokSceneHost>(
    () => ({
      useModelDecorations: () => [],
      renderBlok: (name) => {
        const blok = ui.status === "ready" ? ui.bloks[name] : undefined;
        return blok ? (
          <NewswitchBlok blok={blok} chrome="minimal" sizing="intrinsic" />
        ) : (
          <p className="text-sm text-muted-foreground">
            The backend has no blok "{name}".
          </p>
        );
      },
    }),
    [ui],
  );
}

function NewswitchHosts({ children }: { children: React.ReactNode }) {
  const sceneHost = useSceneHost();
  return (
    <BlokAssetHostProvider value={assetHost}>
      <BlokSceneHostProvider value={sceneHost}>
        {children}
      </BlokSceneHostProvider>
    </BlokAssetHostProvider>
  );
}
