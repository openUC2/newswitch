import { z } from 'zod';
import { useAction, type ActionDefinition } from '@/lib/arkitekt/task';

// --- Shared Models ---
export const CalibratedAxisSchema = z
  .object({
    __identifier: z
      .literal('@newswitch/calibrated_axis')
      .default('@newswitch/calibrated_axis'),
    /** The move, as stage.x */
    move: z.string().describe('The move, as stage.x'),
    /** Where on the axis, as designed, the motor's 0 is */
    zero_um: z
      .number()
      .describe("Where on the axis, as designed, the motor's 0 is"),
    /** How far that is from where the design takes it to be */
    shift_um: z
      .number()
      .describe('How far that is from where the design takes it to be'),
    /** When it was measured, ISO 8601 */
    measured: z.string().describe('When it was measured, ISO 8601'),
  })
  .brand('@newswitch/calibrated_axis')
  .describe(
    'Where on its axis the motor of a move counts from, once homed (`calibrate_axes`).',
  );
export type CalibratedAxis = z.input<typeof CalibratedAxisSchema>;
export type CalibratedAxisOutput = z.infer<typeof CalibratedAxisSchema>;

// --- Schemas ---
export const CalibrateAxesArgsSchema = z.object({
  /** The camera whose image the point is in the middle of; by default, the first
that is on. */
  detector_name: z
    .string()
    .describe(
      'The camera whose image the point is in the middle of; by default, the first\nthat is on.',
    )
    .nullable()
    .optional(),
  /** Which moves to calibrate (``stage.x``); by default, all that the design says. */
  moves: z
    .array(z.string())
    .describe(
      'Which moves to calibrate (``stage.x``); by default, all that the design says.',
    )
    .nullable()
    .optional(),
});
export const CalibrateAxesReturnSchema = z.object({
  /** Where each motor counts from. */
  return0: z.array(
    CalibratedAxisSchema.describe(
      'Where on its axis the motor of a move counts from, once homed (`calibrate_axes`).',
    ),
  ),
});

// --- Types ---
// Args is the INPUT type (what you construct and pass to the hook; useAction parses it).
// Return is the OUTPUT type (what comes back, already parsed).
export type CalibrateAxesArgs = z.input<typeof CalibrateAxesArgsSchema>;
export type CalibrateAxesReturn = z.infer<typeof CalibrateAxesReturnSchema>;

// --- Definition ---
export const CalibrateAxesDefinition: ActionDefinition<
  CalibrateAxesArgs,
  CalibrateAxesReturn
> = {
  name: 'calibrate_axes',
  appKey: 'default',
  description:
    "Calibrate where the stage's axes count from: its endstops against the design's zero.\n\nFirst home the stage, bring the sample's reference point (the one the design is traced with:\n`just check-setup` names it) into the middle of the image, and focus it. Then call this: the\ndesign says where the stage is now. Nothing moves; where everything is has other numbers from\nthen on, and an axis goes as far as both its design and its motor do.",
  argsSchema: CalibrateAxesArgsSchema,
  returnSchema: CalibrateAxesReturnSchema,
  lockKeys: ['motion'],
};

/**
 * Calibrate where the stage's axes count from: its endstops against the design's zero.

First home the stage, bring the sample's reference point (the one the design is traced with:
`just check-setup` names it) into the middle of the image, and focus it. Then call this: the
design says where the stage is now. Nothing moves; where everything is has other numbers from
then on, and an axis goes as far as both its design and its motor do.
 */
export const useCalibrateAxes = () => {
  return useAction(CalibrateAxesDefinition);
};
