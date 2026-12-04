#!/usr/bin/env python3
"""Generate the `service call audio <code>` command for
IAudioService.setDeviceVolume(speaker, STREAM_MUSIC, index) from a
device's own framework.jar.

The version-dependent parts (transaction code, parcel field order of
VolumeInfo / AudioDeviceAttributes) are read from the dex bytecode.
If the layout ever differs from the expected shape, this script fails
loudly instead of emitting a wrong command.

Usage: gen_command.py <framework.jar> [target_index] [max_index]
Requires: pip install androguard
Verified 2026-12-04 against POCO F7 Ultra HyperOS 4 (Android 17):
output for index 0 reproduces the command proven on the device.
"""
import sys, zipfile, io

# androguard (<=4.1.4) does not know the DomapiApiFlag values used by
# Android 17 (SDK 37) dex files and raises ValueError while parsing.
# Tolerate unknown values by mapping them to NONE before importing DEX.
import androguard.core.dex as _dexmod

_flag = _dexmod.HiddenApiClassDataItem.DomapiApiFlag
_flag._missing_ = classmethod(lambda cls, value: cls.NONE)
from androguard.core.dex import DEX

# Semantic values (stable AOSP constants / builder defaults)
VOLUME_INFO_VALUES = {  # field name -> value or placeholder
    "mUsesStreamType": "1",   # Builder(streamType) sets true; writeBoolean -> i32
    "mStreamType": "3",       # AudioManager.STREAM_MUSIC
    "mHasMuteState": "0",     # setMuted() never called
    "mIsMuted": "0",
    "mVolIndex": "{index}",
    "mMinVolIndex": "0",
    "mMaxVolIndex": "{max}",
}
ADA_VALUES = {
    "mRole": "0",             # AudioDeviceAttributes.ROLE_OUTPUT
    "mType": "2",             # AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
    "mNativeType": "2",       # AudioSystem.DEVICE_OUT_SPEAKER
}
ADA_STRING_FIELDS = ["mAddress", "mName"]           # both "" for the 3-arg ctor
ADA_ARRAY_FIELDS = ["mAudioProfiles", "mAudioDescriptors"]  # empty lists -> i32 0

def load_classes(jar_path):
    classes = {}
    z = zipfile.ZipFile(jar_path)
    for name in z.namelist():
        if name.endswith(".dex"):
            d = DEX(z.read(name))
            for cls in d.get_classes():
                classes[cls.get_name()] = cls
    return classes

def field_order(cls, method_name):
    """Return the ordered list of fields a writeToParcel writes, by kind."""
    seq = []
    pending_field = None
    for m in cls.get_methods():
        if m.get_name() == method_name:
            for ins in m.get_code().get_bc().get_instructions():
                op, out = ins.get_name(), ins.get_output()
                if op.startswith("iget"):
                    pending_field = out.split("->")[1].split(" ")[0]
                elif op in ("invoke-virtual", "invoke-interface") and pending_field:
                    if "writeInt" in out or "writeBoolean" in out:
                        seq.append(("int", pending_field)); pending_field = None
                    elif "writeString" in out:
                        seq.append(("str", pending_field)); pending_field = None
                    elif "writeParcelableArray" in out:
                        seq.append(("arr", pending_field)); pending_field = None
    return seq

def main():
    jar = sys.argv[1]
    index = sys.argv[2] if len(sys.argv) > 2 else "0"
    maxidx = sys.argv[3] if len(sys.argv) > 3 else "150"
    classes = load_classes(jar)

    stub = classes["Landroid/media/IAudioService$Stub;"]
    code = None
    for fld in stub.get_fields():
        if fld.get_name() == "TRANSACTION_setDeviceVolume":
            code = fld.get_init_value().get_value()
    assert code, "TRANSACTION_setDeviceVolume not found"

    args = []
    # VolumeInfo typed object: non-null marker, then writeToParcel fields
    args.append("i32 1")
    for kind, fname in field_order(classes["Landroid/media/VolumeInfo;"], "writeToParcel"):
        assert kind == "int" and fname in VOLUME_INFO_VALUES, f"VolumeInfo layout changed: {kind} {fname}"
        args.append("i32 " + VOLUME_INFO_VALUES[fname].format(index=index, max=maxidx))
    # AudioDeviceAttributes typed object
    args.append("i32 1")
    for kind, fname in field_order(classes["Landroid/media/AudioDeviceAttributes;"], "writeToParcel"):
        if kind == "int":
            assert fname in ADA_VALUES, f"ADA layout changed: {fname}"
            args.append("i32 " + ADA_VALUES[fname])
        elif kind == "str":
            assert fname in ADA_STRING_FIELDS, f"ADA layout changed: {fname}"
            args.append('s16 ""')
        elif kind == "arr":
            assert fname in ADA_ARRAY_FIELDS, f"ADA layout changed: {fname}"
            args.append("i32 0")
        else:
            raise AssertionError(f"ADA unexpected write kind {kind}")
    args.append("s16 android")  # callingPackage
    print(f"service call audio {code} " + " ".join(args))

if __name__ == "__main__":
    main()
