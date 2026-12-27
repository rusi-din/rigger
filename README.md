# Rigger

Rigger is a Blender extension for building and binding custom armatures from movable Empty guide points. It replaces repetitive manual bone placement, naming, mirroring, and chain parenting with a point-to-point workflow that works for creatures and characters without relying on fixed templates.

## Demo Video

[Watch the demo video](https://github.com/rusi-din/rigger/blob/a0c15aa10e5d6947dde95081dd72b2e984a8d86f/demo.mp4)

The demo shows placing and extending guide chains, generating an armature, then switching to Pose mode to demonstrate the bound mesh following the rig.

## Install

For Blender 4.2+ and Blender 5.x:

1. Download or create a `.zip` containing `blender_manifest.toml` and `__init__.py` at the archive root. They are in `point_to_point_rig_builder/` in this repo.
2. In Blender, open **Edit > Preferences > Get Extensions**, then use **Install from Disk** to select the ZIP.
3. Enable **Rigger**. The panel appears in the 3D Viewport Sidebar (`N`) under **Rigger**.

To run from source instead, open `point_to_point_rig_builder/__init__.py` in Blender’s **Scripting** workspace and click **Run Script**. This registers the panel for the current Blender session.

## Quick use

1. Choose a target mesh, then click **New Chain** and position its Start and End points on the model.
2. Select a guide point and click **Extend From Active Point** to branch a chain. Rename chains and set segments, **Mirror X**, or **Add IK** as needed.
3. Click **Generate Armature** to build the rig and bind the selected target mesh. Move the generated controls in Pose mode to check the result.

The same workflow can shape a segmented worm, a snail with branched eyestalks, a human with limbs, or an octopus with eight tentacle chains.

## Credits & Codex

- Bug report: Thanks to [@eklavypatel](https://github.com/eklavypatel) for reporting the `Clear Guides` bug where IK target empties were deleted and broke Pose mode IK constraints.
- Built with Codex assistance.
