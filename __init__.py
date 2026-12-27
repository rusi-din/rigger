"""Rigger extension for Blender 4.2+."""

import bpy
import uuid
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Operator, Panel, PropertyGroup, UIList
from mathutils import Vector

bl_info = {
    "name": "Rigger",
    "author": "Rigger contributors",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Rigger",
    "description": "Build and bind custom armatures from point-to-point guide chains",
    "category": "Rigging",
}


def _unique_object_name(name):
    """Return an unused object name without relying on Blender name suffixes."""
    if name not in bpy.data.objects:
        return name
    index = 1
    while f"{name}.{index:03d}" in bpy.data.objects:
        index += 1
    return f"{name}.{index:03d}"


def _make_guide(name, location, display_type):
    obj = bpy.data.objects.new(_unique_object_name(name), None)
    obj.empty_display_type = display_type
    obj.empty_display_size = 0.12
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _find_chain(scene, chain_id):
    return next((item for item in scene.rig_builder_chains if item.chain_id == chain_id), None)


def _safe_object_mode(context):
    if context.object and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def _bind_mesh(context, arm_obj, mesh_obj):
    """Bind a mesh with automatic weights, falling back to a plain armature modifier."""
    if not mesh_obj or mesh_obj.type != "MESH":
        return False, "Choose a target mesh or make a mesh active"
    if not arm_obj or arm_obj.type != "ARMATURE":
        return False, "Generate an armature first or select an armature"
    if not any(bone.use_deform for bone in arm_obj.data.bones):
        return False, "The armature has no deform bones to bind"

    _safe_object_mode(context)
    bpy.ops.object.select_all(action="DESELECT")
    mesh_obj.select_set(True)
    arm_obj.select_set(True)
    context.view_layer.objects.active = arm_obj
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        return True, "Mesh bound with automatic weights"
    except Exception as exc:
        # Preserve the mesh transform while adding a usable armature relationship.
        world_matrix = mesh_obj.matrix_world.copy()
        mesh_obj.parent = arm_obj
        mesh_obj.matrix_world = world_matrix
        modifier = next((mod for mod in mesh_obj.modifiers if mod.type == "ARMATURE" and mod.object == arm_obj), None)
        if modifier is None:
            modifier = mesh_obj.modifiers.new(name=f"{arm_obj.name} Deform", type="ARMATURE")
            modifier.object = arm_obj
        return False, f"Automatic weights failed ({exc}); added an Armature modifier without weights"


def _resolve_target_mesh(context):
    mesh = context.scene.rig_builder_target_mesh
    if mesh and mesh.type == "MESH":
        return mesh
    active = context.view_layer.objects.active
    if active and active.type == "MESH":
        return active
    return next((obj for obj in context.selected_objects if obj.type == "MESH"), None)


def _resolve_armature(context):
    active = context.view_layer.objects.active
    if active and active.type == "ARMATURE":
        return active
    arm_obj = context.scene.rig_builder_armature
    return arm_obj if arm_obj and arm_obj.type == "ARMATURE" else None


def _ik_targets_for_armature(arm_obj):
    """Find the IK Empty objects currently owned or used by an armature."""
    if not arm_obj:
        return set()
    armature_id = arm_obj.get("point_rig_id")
    found = {
        obj for obj in bpy.data.objects
        if obj.get("point_rig_ik_target")
        and armature_id
        and obj.get("point_rig_armature_id") == armature_id
    }
    # Also find targets created by earlier Rigger versions, which did not store
    # an owner ID but are still referenced by this armature's IK constraints.
    for pose_bone in arm_obj.pose.bones:
        for constraint in pose_bone.constraints:
            if constraint.type == "IK" and constraint.target and constraint.target.get("point_rig_ik_target"):
                found.add(constraint.target)
    return found


class RIGBUILDER_PG_Chain(PropertyGroup):
    chain_id: StringProperty(options={"HIDDEN"})
    name: StringProperty(name="Chain", default="Chain")
    start_empty: PointerProperty(name="Start", type=bpy.types.Object)
    end_empty: PointerProperty(name="End", type=bpy.types.Object)
    parent_chain: StringProperty(name="Parent Chain ID", options={"HIDDEN"})
    parent_end: EnumProperty(
        name="Parent Joint",
        items=(("START", "Start", "Attach to the parent chain's start"),
               ("END", "End", "Attach to the parent chain's end")),
        default="END",
    )
    segments: IntProperty(name="Segments", default=1, min=1, max=16)
    mirror_x: BoolProperty(name="Mirror X", default=False)
    add_ik: BoolProperty(name="Add IK", default=False)


class RIGBUILDER_UL_Chains(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon="BONE_DATA")
        if item.mirror_x:
            row.label(text="", icon="MOD_MIRROR")
        if item.add_ik:
            row.label(text="", icon="CON_KINEMATIC")


class RIGBUILDER_OT_new_chain(Operator):
    bl_idname = "rig_builder.new_chain"
    bl_label = "New Chain (Start → End)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        base = "Chain"
        start = _make_guide(f"{base}_Start", scene.cursor.location, "SPHERE")
        end = _make_guide(f"{base}_End", scene.cursor.location + Vector((0.0, 0.0, 1.0)), "SPHERE")
        item = scene.rig_builder_chains.add()
        item.chain_id = uuid.uuid4().hex
        item.name = base
        item.start_empty = start
        item.end_empty = end
        scene.rig_builder_index = len(scene.rig_builder_chains) - 1
        bpy.ops.object.select_all(action="DESELECT")
        start.select_set(True)
        end.select_set(True)
        context.view_layer.objects.active = end
        self.report({"INFO"}, "Created a guide chain at the 3D cursor")
        return {"FINISHED"}


class RIGBUILDER_OT_extend_chain(Operator):
    bl_idname = "rig_builder.extend_chain"
    bl_label = "Extend From Active Point"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        start = context.object
        if not start or start.type != "EMPTY":
            self.report({"ERROR"}, "Select a guide Empty to extend from")
            return {"CANCELLED"}
        scene = context.scene
        parent = None
        parent_end = "END"
        for chain in scene.rig_builder_chains:
            if chain.start_empty == start:
                parent, parent_end = chain, "START"
                break
            if chain.end_empty == start:
                parent, parent_end = chain, "END"
                break
        if parent is None:
            self.report({"ERROR"}, "The selected Empty is not a point in a guide chain")
            return {"CANCELLED"}
        end = _make_guide(f"{parent.name}_End", start.location + Vector((0.0, 0.0, 1.0)), "SPHERE")
        item = scene.rig_builder_chains.add()
        item.chain_id = uuid.uuid4().hex
        item.name = f"{parent.name}_Branch"
        item.start_empty = start
        item.end_empty = end
        item.parent_chain = parent.chain_id
        item.parent_end = parent_end
        scene.rig_builder_index = len(scene.rig_builder_chains) - 1
        bpy.ops.object.select_all(action="DESELECT")
        end.select_set(True)
        context.view_layer.objects.active = end
        self.report({"INFO"}, f"Extended from {start.name}; parent set to {parent.name}")
        return {"FINISHED"}


def _chain_points(chain, mirrored=False):
    start = Vector(chain.start_empty.location)
    end = Vector(chain.end_empty.location)
    if mirrored:
        start.x = -start.x
        end.x = -end.x
    return start, end


class RIGBUILDER_OT_generate(Operator):
    bl_idname = "rig_builder.generate"
    bl_label = "Generate Armature"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        target_mesh = _resolve_target_mesh(context)
        chains = list(scene.rig_builder_chains)
        if not chains:
            self.report({"ERROR"}, "Add at least one guide chain first")
            return {"CANCELLED"}
        if any(not c.start_empty or not c.end_empty for c in chains):
            self.report({"ERROR"}, "Every chain needs valid Start and End guide Empties")
            return {"CANCELLED"}
        previous_targets = _ik_targets_for_armature(scene.rig_builder_armature)
        reusable_targets = {
            (obj.get("point_rig_chain_id"), obj.get("point_rig_side", "")): obj
            for obj in previous_targets
            if obj.get("point_rig_chain_id")
        }
        _safe_object_mode(context)

        arm_data = bpy.data.armatures.new("PointRig")
        arm_obj = bpy.data.objects.new(_unique_object_name("PointRig"), arm_data)
        arm_obj["point_rig_id"] = uuid.uuid4().hex
        scene.collection.objects.link(arm_obj)
        bpy.ops.object.select_all(action="DESELECT")
        arm_obj.select_set(True)
        context.view_layer.objects.active = arm_obj
        bpy.ops.object.mode_set(mode="EDIT")
        for bone in list(arm_data.edit_bones):
            arm_data.edit_bones.remove(bone)

        # Track the first/last generated bone for each chain and side, allowing
        # branches to attach to the requested parent endpoint.
        endpoints = {}
        bone_names = {}
        for chain in chains:
            for mirrored, side in ((False, ".L"), (True, ".R")) if chain.mirror_x else ((False, ""),):
                start, end = _chain_points(chain, mirrored)
                delta = end - start
                if delta.length < 1e-6:
                    end.z += 0.001
                    delta = end - start
                previous = None
                made = []
                for index in range(chain.segments):
                    head = start + delta * (index / chain.segments)
                    tail = start + delta * ((index + 1) / chain.segments)
                    label = f"{chain.name}{side}" if chain.segments == 1 else f"{chain.name}_{index + 1:02d}{side}"
                    edit_bone = arm_data.edit_bones.new(label)
                    edit_bone.head, edit_bone.tail = head, tail
                    if previous:
                        edit_bone.parent = previous
                        edit_bone.use_connect = True
                    previous = edit_bone
                    made.append(edit_bone)
                endpoints[(chain.chain_id, side)] = (made[0], made[-1])
                bone_names[(chain.chain_id, side)] = [b.name for b in made]

        # Attach branches after all chains exist, so list order does not matter.
        for chain in chains:
            if not chain.parent_chain:
                continue
            parent = _find_chain(scene, chain.parent_chain)
            if not parent:
                continue
            for mirrored, side in ((False, ".L"), (True, ".R")) if chain.mirror_x else ((False, ""),):
                parent_side = side if parent.mirror_x else ""
                parent_pair = endpoints.get((parent.chain_id, parent_side))
                child_pair = endpoints.get((chain.chain_id, side))
                if not parent_pair or not child_pair:
                    continue
                parent_bone = parent_pair[0] if chain.parent_end == "START" else parent_pair[1]
                child_bone = child_pair[0]
                child_bone.parent = parent_bone
                child_bone.use_connect = (child_bone.head - parent_bone.tail).length < 1e-5

        bpy.ops.object.mode_set(mode="OBJECT")
        reused_targets = set()
        for chain in chains:
            if not chain.add_ik:
                continue
            for mirrored, side in ((False, ".L"), (True, ".R")) if chain.mirror_x else ((False, ""),):
                start, end = _chain_points(chain, mirrored)
                target = reusable_targets.get((chain.chain_id, side))
                if target is None:
                    target = _make_guide(f"{chain.name}{side}_IKTarget", end, "PLAIN_AXES")
                else:
                    target.location = end
                target["point_rig_ik_target"] = True
                target["point_rig_armature_id"] = arm_obj["point_rig_id"]
                target["point_rig_chain_id"] = chain.chain_id
                target["point_rig_side"] = side
                reused_targets.add(target)
                last_name = bone_names[(chain.chain_id, side)][-1]
                pose_bone = arm_obj.pose.bones[last_name]
                constraint = pose_bone.constraints.new("IK")
                constraint.name = f"{chain.name}{side} IK"
                constraint.target = target
                constraint.chain_count = chain.segments

        # Retire targets from removed/disabled IK chains. Targets reused above
        # remain valid controls for the newly generated armature.
        for target in previous_targets - reused_targets:
            bpy.data.objects.remove(target, do_unlink=True)

        arm_obj.show_in_front = True
        arm_obj.data.display_type = "OCTAHEDRAL"
        scene.rig_builder_armature = arm_obj
        bpy.ops.object.select_all(action="DESELECT")
        arm_obj.select_set(True)
        context.view_layer.objects.active = arm_obj
        if scene.rig_builder_bind_to_mesh:
            ok, message = _bind_mesh(context, arm_obj, target_mesh)
            if not ok:
                self.report({"WARNING"}, f"Generated {len(arm_data.bones)} bones; {message}")
                return {"FINISHED"}
        self.report({"INFO"}, f"Generated {len(arm_data.bones)} bones in {arm_obj.name}")
        return {"FINISHED"}


class RIGBUILDER_OT_bind_mesh(Operator):
    bl_idname = "rig_builder.bind_mesh"
    bl_label = "Bind Selected Mesh"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        mesh_obj = _resolve_target_mesh(context)
        arm_obj = _resolve_armature(context)
        ok, message = _bind_mesh(context, arm_obj, mesh_obj)
        if ok:
            self.report({"INFO"}, message)
            return {"FINISHED"}
        self.report({"WARNING"}, message)
        return {"CANCELLED"}


class RIGBUILDER_OT_clear(Operator):
    bl_idname = "rig_builder.clear_guides"
    bl_label = "Clear Guides"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        chain_count = len(scene.rig_builder_chains)
        guides = set()
        for chain in scene.rig_builder_chains:
            if chain.start_empty:
                guides.add(chain.start_empty)
            if chain.end_empty:
                guides.add(chain.end_empty)
        for obj in guides:
            bpy.data.objects.remove(obj, do_unlink=True)
        scene.rig_builder_chains.clear()
        scene.rig_builder_index = 0
        self.report({"INFO"}, f"Cleared {chain_count} guide chains and removed {len(guides)} guide Empties; IK targets kept")
        return {"FINISHED"}


class RIGBUILDER_PT_panel(Panel):
    bl_label = "Rigger"
    bl_idname = "RIGBUILDER_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Rigger"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        layout.prop(scene, "rig_builder_target_mesh", text="Target Mesh")
        layout.prop(scene, "rig_builder_bind_to_mesh", text="Bind After Generate")
        layout.operator("rig_builder.new_chain", icon="EMPTY_AXIS")
        layout.operator("rig_builder.extend_chain", icon="ADD")
        layout.template_list("RIGBUILDER_UL_Chains", "", scene, "rig_builder_chains", scene, "rig_builder_index", rows=4)
        if scene.rig_builder_chains and scene.rig_builder_index < len(scene.rig_builder_chains):
            chain = scene.rig_builder_chains[scene.rig_builder_index]
            box = layout.box()
            box.prop(chain, "name")
            box.prop(chain, "start_empty")
            box.prop(chain, "end_empty")
            box.prop(chain, "segments")
            box.prop(chain, "mirror_x")
            box.prop(chain, "add_ik")
            if chain.parent_chain:
                box.prop(chain, "parent_end")
                parent = _find_chain(scene, chain.parent_chain)
                box.label(text=f"Parent: {parent.name if parent else 'Missing chain'}")
        layout.operator("rig_builder.generate", icon="ARMATURE_DATA")
        layout.operator("rig_builder.bind_mesh", icon="MOD_ARMATURE")
        layout.operator("rig_builder.clear_guides", icon="TRASH")


CLASSES = (
    RIGBUILDER_PG_Chain,
    RIGBUILDER_UL_Chains,
    RIGBUILDER_OT_new_chain,
    RIGBUILDER_OT_extend_chain,
    RIGBUILDER_OT_generate,
    RIGBUILDER_OT_bind_mesh,
    RIGBUILDER_OT_clear,
    RIGBUILDER_PT_panel,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.rig_builder_chains = CollectionProperty(type=RIGBUILDER_PG_Chain)
    bpy.types.Scene.rig_builder_index = IntProperty(default=0)
    bpy.types.Scene.rig_builder_target_mesh = PointerProperty(
        name="Target Mesh",
        type=bpy.types.Object,
        poll=lambda self, obj: obj.type == "MESH",
    )
    bpy.types.Scene.rig_builder_bind_to_mesh = BoolProperty(name="Bind After Generate", default=True)
    bpy.types.Scene.rig_builder_armature = PointerProperty(name="Generated Armature", type=bpy.types.Object, options={"HIDDEN"})


def unregister():
    del bpy.types.Scene.rig_builder_armature
    del bpy.types.Scene.rig_builder_bind_to_mesh
    del bpy.types.Scene.rig_builder_target_mesh
    del bpy.types.Scene.rig_builder_index
    del bpy.types.Scene.rig_builder_chains
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
