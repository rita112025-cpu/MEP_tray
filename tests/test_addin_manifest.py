"""Revit .addin 清單、命令類別與「吊架族群盤點」唯讀性的原始碼檢查（不需 Revit／.NET）。"""
import re
import uuid
import xml.etree.ElementTree as ET

from tests.dotnet_util import ROOT

ADDIN = ROOT / "revit" / "MepTrayImport" / "MepTray.addin"
SRC = ROOT / "revit" / "MepTrayImport"
INV = SRC / "HangerInventoryCommand.cs"


def _code_no_comments(path):
    t = path.read_text(encoding="utf-8")
    t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
    return re.sub(r"//[^\n]*", "", t)


def test_every_command_class_exists_and_ids_unique():
    addins = ET.parse(ADDIN).getroot().findall("AddIn")
    names = {a.findtext("FullClassName") for a in addins}
    assert {"MepTray.Revit.ImportCommand", "MepTray.Revit.HangerInventoryCommand"} <= names
    ids = [str(uuid.UUID(a.findtext("AddInId"))) for a in addins]
    assert len(set(ids)) == len(ids)
    code = "\n".join(p.read_text(encoding="utf-8") for p in SRC.glob("*.cs"))
    for a in addins:
        assert a.get("Type") == "Command"
        assert a.findtext("Assembly") == "MepTrayImport.dll"      # install 腳本以字串取代改寫為絕對路徑
        cls = a.findtext("FullClassName").rsplit(".", 1)[1]
        assert re.search(rf"public\s+class\s+{cls}\s*:\s*IExternalCommand", code), cls
    inv = next(a for a in addins if a.findtext("FullClassName").endswith("HangerInventoryCommand"))
    assert inv.findtext("Text") == "吊架族群盤點"


def test_inventory_is_read_only_by_construction():
    code = _code_no_comments(INV)
    assert "[Transaction(TransactionMode.ReadOnly)]" in code
    for forbidden in ("new Transaction", "SubTransaction", "TransactionGroup", "NewFamilyInstance", ".Delete(", "LoadFamily",
                      "ElementTransformUtils", ".Save(", ".SaveAs(", "Close(true)", ".Set(", "HttpClient", "WebClient",
                      "Task.Run", "new Thread", "ThreadPool", "EditFamily"):
        assert forbidden not in code, forbidden
    assert "fdoc.Close(false)" in code and "openedHere" in code     # 只關閉自己開啟的族文件，且不儲存


def test_fitting_probe_is_read_only_by_construction():
    xml = ADDIN.read_text(encoding="utf-8")
    assert "<FullClassName>MepTray.Revit.FittingProbeCommand</FullClassName>" in xml
    path = SRC / "FittingProbeCommand.cs"
    code = _code_no_comments(path)
    assert re.search(r"\[Transaction\(TransactionMode\.ReadOnly\)\]\s*public class FittingProbeCommand", code)
    for forbidden in ("new Transaction", "SubTransaction", "TransactionGroup", "NewFamilyInstance", ".Delete(", "LoadFamily",
                      "ElementTransformUtils", ".Save(", ".SaveAs(", ".Set(", "CableTray.Create", "NewElbowFitting", "NewTeeFitting",
                      "SetValueString", "SetEntity", "Regenerate", "Activate(", "OpenDocumentFile", "Commit(", "RollBack(",
                      "HttpClient", "WebClient", "EditFamily"):
        assert forbidden not in code, forbidden
    assert not re.search(r"\b(1000|255)\b", code)                  # 不把支撐間距/接頭距離寫死
    # 選取範圍只限電纜架配件：不可把風管等其他 MechanicalFitting 一併收進報告
    pred = re.search(r"static bool IsFitting\(Element e\) =>[^;]*;", code)
    assert pred and "OST_CableTrayFitting" in pred.group(0) and "MechanicalFitting" not in pred.group(0)
    # 診斷欄位：族 Part Type、MEPModel 實際類別、Solid 圓弧邊收進頂層 curves 並如實回報是否截斷
    for needle in ("BuiltInParameter.FAMILY_CONTENT_PART_TYPE", "mep_model_class_full", "is_mechanical_fitting",
                   "curves_listed", "curves_truncated", "arc_edge_count", "curves.Add(ci)",
                   "part_type_enum_name", "part_type_enum_table"):
        assert needle in code, needle


def test_inventory_default_folder_and_no_hardcoded_rules():
    code = INV.read_text(encoding="utf-8")
    assert 'GetEnvironmentVariable("MEPTRAY_RFA_FOLDER")' in code
    assert 'GetEnvironmentVariable("MEPTRAY_HANGER_RFA")' in (SRC / "HangerCalibration.cs").read_text(encoding="utf-8")
    for p in SRC.glob("*.cs"):
        assert not re.search(r"[A-Za-z]:\\", _code_no_comments(p)), f"{p.name}：寫死的磁碟路徑"
    core = (ROOT / "revit" / "MepTray.Core" / "HangerInventory.cs").read_text(encoding="utf-8")
    for src in (code, core):
        assert not re.search(r"\b(1000|255)\b", src)                  # 不把支撐間距/接頭距離寫死


def test_hanger_rollback_and_straight_join_guards():
    placer = _code_no_comments(SRC / "HangerPlacer.cs")
    catch = placer[placer.index("sub.RollBack()"):]
    assert "typeCache.Clear();" in catch[:300] and "planes.Clear();" in catch[:300]      # 回滾後不得沿用已失效的快取
    assert "IsStraightJoin(FamilyPartTypeName(fi))" in placer and "as MechanicalFitting" not in placer
    for f in ("HangerRun.cs", "ConduitHangerRun.cs", "ImportCommand.cs"):
        assert "MarkRolledBack(" in _code_no_comments(SRC / f), f


def test_hanger_commands_registered_with_manual_transaction():
    import re as _re
    xml = (SRC / "MepTray.addin").read_text(encoding="utf-8")
    assert "<FullClassName>MepTray.Revit.AddHangersCommand</FullClassName>" in xml
    run_cs = (SRC / "HangerRun.cs").read_text(encoding="utf-8")
    assert _re.search(r"\[Transaction\(TransactionMode\.Manual\)\]\s*public class AddHangersCommand", run_cs)
    imp = (SRC / "ImportCommand.cs").read_text(encoding="utf-8")
    assert "TransactionGroup" in imp and "Assimilate" in imp and "RollBack" in imp
    placer = (SRC / "HangerPlacer.cs").read_text(encoding="utf-8")
    assert "SubTransaction" in placer and "Unblock" not in placer
    ps = (SRC.parent.parent / "scripts" / "install_revit_addin.ps1").read_text(encoding="utf-8")
    assert "foreach ($a in $addin.RevitAddIns.AddIn)" in ps          # 逐一檢查 manifest 內每個命令類別
    for cls in ("TargetFamilyCommand", "CalibrateHangerCommand"):
        assert f"<FullClassName>MepTray.Revit.{cls}</FullClassName>" in xml
    tgt = (SRC / "TargetFamilyCommand.cs").read_text(encoding="utf-8")
    assert _re.search(r"\[Transaction\(TransactionMode\.ReadOnly\)\]\s*public class TargetFamilyCommand", tgt)
    assert "new Transaction" not in tgt and ".Save(" not in tgt and ".SaveAs(" not in tgt
    cal = (SRC / "CalibrateHangerCommand.cs").read_text(encoding="utf-8")
    assert _re.search(r"\[Transaction\(TransactionMode\.Manual\)\]\s*public class CalibrateHangerCommand", cal)
    assert "group.RollBack()" in cal and "trial?.RollBack()" in cal
    assert "SaveAs" not in cal and "EditFamily" not in cal          # 不開啟/儲存原族檔
    inv = (SRC / "HangerInventoryCommand.cs").read_text(encoding="utf-8")
    assert "[Transaction(TransactionMode.ReadOnly)]" in inv