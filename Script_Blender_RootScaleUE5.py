"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  UE5 EXPORT RIG TOOL — General Purpose
  Blender → Unreal Engine 5
  Based on UE5 Export Rig Creator v4 (confirmed working logic)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

HOW TO USE:
  1. Select your Armature + Mesh(es) in the viewport
  2. Scripting tab → Run Script (Alt+P)
  3. FBX lands in EXPORT_PATH if AUTO_EXPORT = True
     or just run again manually after inspecting UE_Export
"""

import bpy
import os

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  QUICK CONFIG — only touch this block
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

EXPORT_COLLECTION_NAME = "UE_Export"        # collection created in your scene
EXPORT_PATH            = "C:/UE5_Exports/"  # where the FBX lands
EXPORT_FILENAME        = ""                 # blank = auto-name from mesh name
ARM_SCALE_FACTOR       = 100.0              # scale applied to armature ONLY
RESET_MESH_SCALE       = True               # force mesh object scale to (1,1,1) before armature scale
HIDE_ORIGINAL          = True               # hide original armature + collection after copy
AUTO_EXPORT            = True               # True = also run FBX export immediately after rig is built

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  INTERNALS — don't touch below unless you know what you're doing
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def log(msg):
    print(f"[UE5 Export] {msg}")


# ─── Step 1: Validate selection ───────────────────────────────────────────────

def get_selection():
    selected  = bpy.context.selected_objects
    armature  = None
    meshes    = []

    for obj in selected:
        if obj.type == 'ARMATURE':
            armature = obj
        elif obj.type == 'MESH':
            meshes.append(obj)

    if not armature:
        raise Exception("❌ No armature in selection — select Armature + Mesh(es) first.")
    if not meshes:
        raise Exception("❌ No mesh in selection — select Armature + Mesh(es) first.")

    log(f"Source armature : {armature.name}")
    log(f"Source meshes   : {[m.name for m in meshes]}")
    return armature, meshes


# ─── Step 2: Get or create export collection (clears previous run) ────────────

def get_or_create_collection(name):
    if name in bpy.data.collections:
        col = bpy.data.collections[name]
        for obj in list(col.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        log(f"Cleared existing '{name}' collection.")
    else:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
        log(f"Created collection '{name}'.")
    return col


# ─── Step 3: Duplicate armature → rename to "Armature" ───────────────────────

def duplicate_armature(armature, export_col):
    arm_copy      = armature.copy()
    arm_copy.data = armature.data.copy()

    arm_copy.name      = "Armature"
    arm_copy.data.name = "Armature"

    export_col.objects.link(arm_copy)
    log(f"'{armature.name}' → duplicated and renamed to 'Armature'")
    return arm_copy


# ─── Step 4: Duplicate meshes → re-link modifier + re-parent ─────────────────
#
#  WHY no explicit mesh scaling:
#  The armature modifier drives vertex positions using bone transforms.
#  Once the armature is scaled ×100 (and applied), the bones live in 100x space.
#  The mesh vertices follow automatically — scaling the mesh object too would
#  be redundant and would double-apply the offset.

def duplicate_meshes(meshes, arm_copy, export_col):
    mesh_copies = []

    for mesh in meshes:
        mesh_copy      = mesh.copy()
        mesh_copy.data = mesh.data.copy()
        export_col.objects.link(mesh_copy)

        for mod in mesh_copy.modifiers:
            if mod.type == 'ARMATURE':
                mod.object = arm_copy
                log(f"  [{mesh_copy.name}] armature modifier re-linked → 'Armature'")

        mesh_copy.parent                = arm_copy
        mesh_copy.matrix_parent_inverse = arm_copy.matrix_world.inverted()

        mesh_copies.append(mesh_copy)
        log(f"'{mesh.name}' → duplicated as '{mesh_copy.name}'")

    return mesh_copies


# ─── Step 5: Reset mesh scale to (1,1,1) and apply ───────────────────────────

def reset_mesh_scale(mesh_copies):
    for mesh_copy in mesh_copies:
        bpy.ops.object.select_all(action='DESELECT')
        mesh_copy.select_set(True)
        bpy.context.view_layer.objects.active = mesh_copy
        mesh_copy.scale = (1.0, 1.0, 1.0)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        log(f"[{mesh_copy.name}] scale reset to (1,1,1) and applied.")


# ─── Step 6: Scale ONLY the armature, then apply ─────────────────────────────

def scale_and_apply_armature(arm_copy, factor):
    bpy.ops.object.select_all(action='DESELECT')
    arm_copy.select_set(True)
    bpy.context.view_layer.objects.active = arm_copy

    arm_copy.scale = (
        arm_copy.scale.x * factor,
        arm_copy.scale.y * factor,
        arm_copy.scale.z * factor,
    )

    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    log(f"Armature scaled ×{factor} → applied. Scale now: {arm_copy.scale[:]}")


# ─── Step 6b: Apply scale on meshes after armature scale ─────────────────────

def apply_mesh_scale(mesh_copies):
    for mesh_copy in mesh_copies:
        bpy.ops.object.select_all(action='DESELECT')
        mesh_copy.select_set(True)
        bpy.context.view_layer.objects.active = mesh_copy
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        log(f"[{mesh_copy.name}] scale applied after armature scale. Scale now: {mesh_copy.scale[:]}")


# ─── Step 7: Hide original armature + its collection ─────────────────────────

def _find_layer_collection(layer_col, name):
    if layer_col.collection.name == name:
        return layer_col
    for child in layer_col.children:
        result = _find_layer_collection(child, name)
        if result:
            return result
    return None

def hide_originals(armature):
    armature.hide_set(True)
    armature.hide_render = True

    for col in armature.users_collection:
        lc = _find_layer_collection(bpy.context.view_layer.layer_collection, col.name)
        if lc and col.name != EXPORT_COLLECTION_NAME:
            lc.hide_viewport = True

    log("Original armature + collection hidden.")


# ─── Step 8: Export FBX ───────────────────────────────────────────────────────

def export_fbx(arm_copy, mesh_copies):
    os.makedirs(EXPORT_PATH, exist_ok=True)

    if not EXPORT_FILENAME:
        base = mesh_copies[0].name if mesh_copies else arm_copy.name
        base = base.rsplit(".", 1)[0]
        filename = f"{base}_UE5.fbx"
    else:
        filename = EXPORT_FILENAME

    filepath = os.path.join(EXPORT_PATH, filename)

    bpy.ops.object.select_all(action='DESELECT')
    for obj in [arm_copy] + mesh_copies:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_copy

    bpy.ops.export_scene.fbx(
        filepath                 = filepath,
        use_selection            = True,
        global_scale             = 1.0,
        apply_unit_scale         = True,
        apply_scale_options      = 'FBX_SCALE_NONE',
        axis_forward             = '-Z',
        axis_up                  = 'Y',
        bake_space_transform     = True,
        object_types             = {'ARMATURE', 'MESH'},
        use_mesh_modifiers       = True,
        mesh_smooth_type         = 'FACE',
        use_tspace               = True,
        use_armature_deform_only = True,
        add_leaf_bones           = False,
        primary_bone_axis        = 'Y',
        secondary_bone_axis      = 'X',
        bake_anim                = False,   # flip to True if exporting animations
    )

    log(f"✅ FBX exported → {filepath}")
    return filepath


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  MAIN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

armature,  meshes    = get_selection()
export_col           = get_or_create_collection(EXPORT_COLLECTION_NAME)
arm_copy             = duplicate_armature(armature, export_col)
mesh_copies          = duplicate_meshes(meshes, arm_copy, export_col)

if RESET_MESH_SCALE:
    reset_mesh_scale(mesh_copies)         # Step 5 — clean slate before armature scale

scale_and_apply_armature(arm_copy, ARM_SCALE_FACTOR)  # Step 6 — scale + apply armature

apply_mesh_scale(mesh_copies)             # Step 6b — re-apply mesh scale, dirty from parent

if HIDE_ORIGINAL:
    hide_originals(armature)

if AUTO_EXPORT:
    export_fbx(arm_copy, mesh_copies)

bpy.ops.object.select_all(action='DESELECT')
for obj in [arm_copy] + mesh_copies:
    obj.select_set(True)
bpy.context.view_layer.objects.active = arm_copy

log("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
log("  DONE — UE_Export rig ready.")
log("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")