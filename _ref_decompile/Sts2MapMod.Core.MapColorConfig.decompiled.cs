using System;
using System.Collections.Generic;
using System.Linq;

namespace Sts2MapMod.Core;

public sealed class MapColorConfig
{
	public bool Enabled { get; set; } = true;

	public bool ColorNodeIcon { get; set; } = true;

	public bool ColorPathLine { get; set; }

	public bool AffectCompletedNodes { get; set; } = true;

	public bool AffectUnreachableNodes { get; set; } = true;

	public bool VerifyDiagnosticTintMapScreen { get; set; }

	public bool VerifyGodotPrint { get; set; }

	public bool HotReloadConfigOnMap { get; set; } = true;

	public bool EnableNeowOptionExpansion { get; set; }

	public int NeowDisplayedOptionCount { get; set; } = 3;

	public bool RouteAnalysisEnabled { get; set; } = true;

	public bool ShowLegendPanel { get; set; }

	public bool AllowLegendPanelDrag { get; set; } = true;

	public bool RouteRequireShopByDefault { get; set; } = true;

	public ModLanguageMode ModLanguageMode { get; set; }

	public int MinimumVisibleLogLevel { get; set; } = 2;

	public float RouteScoreEliteWeight { get; set; } = 6f;

	public float RouteScoreRestWeight { get; set; } = 3f;

	public float RouteScoreRestLowHpPerStepBonus { get; set; } = 1f;

	public float RouteScoreRestUpgradeTargetBonus { get; set; } = 1.5f;

	public float RouteScoreUnknownWeight { get; set; } = 2f;

	public float RouteScoreMonsterWeight { get; set; } = 3f;

	public float RouteScoreMonsterAct1Bonus { get; set; } = 2f;

	public float RouteScoreMonsterAct3Penalty { get; set; } = -1f;

	public float RouteScoreShopWeight { get; set; } = 3f;

	public float RouteScoreShopNoShopPenalty { get; set; } = -10f;

	public float RouteScoreShopExtraBonus { get; set; } = -3f;

	public float RouteScoreShopLateBonus { get; set; } = 6f;

	public float RouteScoreShopAffordableBonus { get; set; } = 5f;

	public float RouteScoreShopLowGoldPenalty { get; set; } = -5f;

	public float RouteScoreTreasureWeight { get; set; } = 6f;

	public float RouteScoreUnknownAct1MonsterOffset { get; set; } = -1f;

	public float RouteScoreEliteRiskHpThreshold { get; set; } = 0.45f;

	public float RouteScoreEliteRiskPenalty { get; set; } = -8f;

	public float RouteScoreEliteSafeHpThreshold { get; set; } = 0.7f;

	public float RouteScoreEliteSafeBonus { get; set; } = 3f;

	public float RouteScoreEliteAct1Penalty { get; set; } = -2f;

	public float RouteScoreEliteNoRestPenalty { get; set; } = -10f;

	public float RouteScoreEliteRestBonus { get; set; } = 5f;

	public float RouteScoreNoRestLowHpThreshold { get; set; } = 0.45f;

	public float RouteScoreNoRestLowHpPenalty { get; set; } = -8f;

	public float RouteScoreShopTimingFallbackWeight { get; set; } = 6f;

	public float RouteScoreShopIdealTimingRatio { get; set; } = 0.62f;

	public float RouteScoreShopTimingWindow { get; set; } = 0.42f;

	public float RouteScoreShopLateReasonThreshold { get; set; } = 0.45f;

	public float RouteScoreShopEarlyThreshold { get; set; } = 0.5f;

	public float RouteScoreShopEarlyFullThreshold { get; set; } = 0.18f;

	public float RouteScoreShopEarlyRange { get; set; } = 0.32f;

	public float RouteScoreShopEarlyPenaltyVeryEarlyThreshold { get; set; } = 0.22f;

	public float RouteScoreShopEarlyPenaltyMinVeryEarly { get; set; } = 10f;

	public float RouteScoreShopEarlyPenaltyMinEarly { get; set; } = 6f;

	public float RouteScoreShopEarlyPenaltyBaseBonusVeryEarly { get; set; } = 8f;

	public float RouteScoreShopEarlyPenaltyBaseBonusEarly { get; set; } = 4f;

	public float RouteScoreShopEarlyAffordabilityScale { get; set; } = 0.8f;

	public float RouteScoreShopSingleAffordableBonus { get; set; } = 1f;

	public float RouteScoreShopDiscountRelicBonus { get; set; } = 2f;

	public float RoutePanelX { get; set; } = -1f;

	public float RoutePanelY { get; set; } = -1f;

	public float RoutePanelWidth { get; set; } = 396f;

	public float RoutePanelHeight { get; set; } = 720f;

	public bool RoutePanelCollapsed { get; set; }

	public float LegendPanelX { get; set; } = -1f;

	public float LegendPanelY { get; set; } = -1f;

	public float LegendPanelWidth { get; set; } = -1f;

	public float LegendPanelHeight { get; set; } = -1f;

	public bool RouteStylePresetsSeeded { get; set; }

	public string? RouteStylePresetBuiltInSyncVersion { get; set; }

	public string? ActiveRouteStylePresetId { get; set; }

	public List<RouteStylePreset> RouteStylePresets { get; set; } = new List<RouteStylePreset>();

	public string? ActiveRouteCustomPresetId { get; set; }

	public List<RouteCustomPreset> RouteCustomPresets { get; set; } = new List<RouteCustomPreset>();

	public RoomTypeColorSettings Monster { get; set; } = new RoomTypeColorSettings
	{
		Color = "#D7C5B3",
		Alpha = 0.98f
	};

	public RoomTypeColorSettings Elite { get; set; } = new RoomTypeColorSettings
	{
		Color = "#8A4D7B",
		Alpha = 1f
	};

	public RoomTypeColorSettings Rest { get; set; } = new RoomTypeColorSettings
	{
		Color = "#B94132",
		Alpha = 1f
	};

	public RoomTypeColorSettings Shop { get; set; } = new RoomTypeColorSettings
	{
		Color = "#66751F",
		Alpha = 1f
	};

	public RoomTypeColorSettings Treasure { get; set; } = new RoomTypeColorSettings
	{
		Color = "#7A8798",
		Alpha = 1f
	};

	public RoomTypeColorSettings Event { get; set; } = new RoomTypeColorSettings
	{
		Color = "#8A6A1C",
		Alpha = 0.98f
	};

	public RoomTypeColorSettings Boss { get; set; } = new RoomTypeColorSettings
	{
		Color = "#E67E22",
		Alpha = 1f
	};

	public RoomTypeColorSettings Unknown { get; set; } = new RoomTypeColorSettings
	{
		Color = "#8A6A1C",
		Alpha = 0.98f
	};

	public RoomTypeColorSettings Custom { get; set; } = new RoomTypeColorSettings
	{
		Color = "#C9D1DC",
		Alpha = 1f
	};

	public static MapColorConfig CreateDefault()
	{
		return new MapColorConfig();
	}

	public void EnsureRouteStylePresetsSeeded(string balancedName, string eliteName, string safeName, string questionName, string currentVersion)
	{
		bool flag = RouteStylePresetsSeeded || !string.IsNullOrWhiteSpace(RouteStylePresetBuiltInSyncVersion) || !string.IsNullOrWhiteSpace(ActiveRouteStylePresetId) || (RouteStylePresets?.Count ?? 0) > 0;
		if (RouteStylePresets == null)
		{
			List<RouteStylePreset> list = (RouteStylePresets = new List<RouteStylePreset>());
		}
		if (!RouteStylePresetsSeeded && RouteStylePresets.Count > 0)
		{
			RouteStylePresetsSeeded = true;
		}
		if (!RouteStylePresetsSeeded)
		{
			RouteStylePresets.Add(RouteStylePreset.CreateBalancedDefault(balancedName));
			RouteStylePresets.Add(RouteStylePreset.CreateEliteDefault(eliteName));
			RouteStylePresets.Add(RouteStylePreset.CreateSafeDefault(safeName));
			RouteStylePresets.Add(RouteStylePreset.CreateQuestionDefault(questionName));
			RouteStylePresetsSeeded = true;
			RouteStylePresetBuiltInSyncVersion = currentVersion;
		}
		if (string.IsNullOrWhiteSpace(RouteStylePresetBuiltInSyncVersion) || !string.Equals(RouteStylePresetBuiltInSyncVersion, currentVersion, StringComparison.OrdinalIgnoreCase) || BuiltInRouteStylePresetsNeedSync(balancedName, eliteName, safeName, questionName))
		{
			RenameCustomStylePresetsForBuiltInNames(new string[4] { balancedName, eliteName, safeName, questionName });
			EnsureBuiltInRouteStylePreset("sts2_map_mod_style_balanced", balancedName, RouteStylePreset.CreateBalancedDefault(balancedName));
			EnsureBuiltInRouteStylePreset("sts2_map_mod_style_elite", eliteName, RouteStylePreset.CreateEliteDefault(eliteName));
			EnsureBuiltInRouteStylePreset("sts2_map_mod_style_safe", safeName, RouteStylePreset.CreateSafeDefault(safeName));
			EnsureBuiltInRouteStylePreset("sts2_map_mod_style_question", questionName, RouteStylePreset.CreateQuestionDefault(questionName));
			RouteStylePresetBuiltInSyncVersion = currentVersion;
		}
		if (!flag && LooksLikeLegacyDefaultRouteWeights())
		{
			RouteStylePreset routeStylePreset = RouteStylePresets.FirstOrDefault((RouteStylePreset p) => string.Equals(p.Id, "sts2_map_mod_style_balanced", StringComparison.OrdinalIgnoreCase));
			if (routeStylePreset != null)
			{
				routeStylePreset.ApplyTo(this);
				ActiveRouteStylePresetId = routeStylePreset.Id;
				ActiveRouteCustomPresetId = null;
			}
		}
		if (!string.IsNullOrWhiteSpace(ActiveRouteStylePresetId) && RouteStylePresets.All((RouteStylePreset p) => !string.Equals(p.Id, ActiveRouteStylePresetId, StringComparison.OrdinalIgnoreCase)))
		{
			ActiveRouteStylePresetId = RouteStylePresets.FirstOrDefault()?.Id;
		}
	}

	private bool LooksLikeLegacyDefaultRouteWeights()
	{
		if (NearlyEqual(RouteScoreEliteWeight, 1f) && NearlyEqual(RouteScoreRestWeight, 1f) && NearlyEqual(RouteScoreRestLowHpPerStepBonus, 1f) && NearlyEqual(RouteScoreRestUpgradeTargetBonus, 1.5f) && NearlyEqual(RouteScoreUnknownWeight, 1f) && NearlyEqual(RouteScoreMonsterWeight, 1f) && NearlyEqual(RouteScoreShopWeight, 3f) && NearlyEqual(RouteScoreShopNoShopPenalty, -10f) && NearlyEqual(RouteScoreShopExtraBonus, -2f) && NearlyEqual(RouteScoreShopLateBonus, 6f) && NearlyEqual(RouteScoreShopAffordableBonus, 5f))
		{
			return NearlyEqual(RouteScoreShopLowGoldPenalty, -4f);
		}
		return false;
	}

	private static bool NearlyEqual(float left, float right)
	{
		return Math.Abs(left - right) < 0.0001f;
	}

	private bool BuiltInRouteStylePresetsNeedSync(string balancedName, string eliteName, string safeName, string questionName)
	{
		if (!BuiltInRouteStylePresetNeedsSync("sts2_map_mod_style_balanced", RouteStylePreset.CreateBalancedDefault(balancedName)) && !BuiltInRouteStylePresetNeedsSync("sts2_map_mod_style_elite", RouteStylePreset.CreateEliteDefault(eliteName)) && !BuiltInRouteStylePresetNeedsSync("sts2_map_mod_style_safe", RouteStylePreset.CreateSafeDefault(safeName)))
		{
			return BuiltInRouteStylePresetNeedsSync("sts2_map_mod_style_question", RouteStylePreset.CreateQuestionDefault(questionName));
		}
		return true;
	}

	private bool BuiltInRouteStylePresetNeedsSync(string id, RouteStylePreset template)
	{
		RouteStylePreset routeStylePreset = RouteStylePresets.FirstOrDefault((RouteStylePreset p) => string.Equals(p.Id, id, StringComparison.OrdinalIgnoreCase));
		if (routeStylePreset == null)
		{
			return true;
		}
		if (string.Equals(routeStylePreset.Name, template.Name, StringComparison.Ordinal))
		{
			return !routeStylePreset.HasSameValues(template);
		}
		return true;
	}

	public void EnsureRouteCustomPresetSeeded(string act1Name, string act2Name, string act3Name)
	{
		if (RouteCustomPresets == null)
		{
			List<RouteCustomPreset> list = (RouteCustomPresets = new List<RouteCustomPreset>());
		}
		EnsureBuiltInPreset("sts2_map_mod_builtin_act1", act1Name, RouteCustomPreset.CreateAct1Default(act1Name));
		EnsureBuiltInPreset("sts2_map_mod_builtin_act2", act2Name, RouteCustomPreset.CreateAct2Default(act2Name));
		EnsureBuiltInPreset("sts2_map_mod_builtin_act3", act3Name, RouteCustomPreset.CreateAct3Default(act3Name));
		RouteCustomPresets = RouteCustomPresets.OrderBy((RouteCustomPreset p) => p.Id switch
		{
			"sts2_map_mod_builtin_act1" => 0, 
			"sts2_map_mod_builtin_act2" => 1, 
			"sts2_map_mod_builtin_act3" => 2, 
			_ => 3, 
		}).ThenBy<RouteCustomPreset, string>((RouteCustomPreset p) => p.Name, StringComparer.OrdinalIgnoreCase).ToList();
		if (string.IsNullOrWhiteSpace(ActiveRouteCustomPresetId) || RouteCustomPresets.All((RouteCustomPreset p) => !string.Equals(p.Id, ActiveRouteCustomPresetId, StringComparison.OrdinalIgnoreCase)))
		{
			ActiveRouteCustomPresetId = "sts2_map_mod_builtin_act2";
		}
	}

	private void EnsureBuiltInPreset(string id, string name, RouteCustomPreset template)
	{
		if (RouteCustomPresets.FirstOrDefault((RouteCustomPreset p) => string.Equals(p.Id, id, StringComparison.OrdinalIgnoreCase)) == null)
		{
			RouteCustomPresets.Add(template);
		}
	}

	private void EnsureBuiltInRouteStylePreset(string id, string name, RouteStylePreset template)
	{
		RouteStylePreset routeStylePreset = RouteStylePresets.FirstOrDefault((RouteStylePreset p) => string.Equals(p.Id, id, StringComparison.OrdinalIgnoreCase));
		if (routeStylePreset == null)
		{
			RouteStylePresets.Add(template);
			return;
		}
		routeStylePreset.Name = name;
		routeStylePreset.CopyValuesFrom(template);
	}

	private void RenameCustomStylePresetsForBuiltInNames(IEnumerable<string> builtInNames)
	{
		HashSet<string> hashSet = builtInNames.Where((string name) => !string.IsNullOrWhiteSpace(name)).ToHashSet<string>(StringComparer.OrdinalIgnoreCase);
		if (hashSet.Count == 0)
		{
			return;
		}
		HashSet<string> hashSet2 = (from p in RouteStylePresets
			where !RouteStylePreset.IsBuiltInId(p.Id)
			select p.Name into name
			where !string.IsNullOrWhiteSpace(name)
			select name).ToHashSet<string>(StringComparer.OrdinalIgnoreCase);
		foreach (RouteStylePreset item in RouteStylePresets.Where((RouteStylePreset p) => !RouteStylePreset.IsBuiltInId(p.Id)))
		{
			if (!string.IsNullOrWhiteSpace(item.Name) && hashSet.Contains(item.Name))
			{
				hashSet2.Remove(item.Name);
				item.Name = MakeUniqueRouteStylePresetName(item.Name, hashSet, hashSet2);
				hashSet2.Add(item.Name);
			}
		}
	}

	private static string MakeUniqueRouteStylePresetName(string baseName, ISet<string> reservedNames, ISet<string> usedNames)
	{
		string text = (string.IsNullOrWhiteSpace(baseName) ? "Style Preset" : baseName.Trim());
		if (!reservedNames.Contains(text) && !usedNames.Contains(text))
		{
			return text;
		}
		for (int i = 1; i < 1000; i++)
		{
			string text2 = $"{text}-{i}";
			if (!reservedNames.Contains(text2) && !usedNames.Contains(text2))
			{
				return text2;
			}
		}
		return $"{text}-{Guid.NewGuid():N}";
	}

	public void RestoreRecommendedColorDefaults()
	{
		MapColorConfig mapColorConfig = CreateDefault();
		Enabled = mapColorConfig.Enabled;
		ColorNodeIcon = mapColorConfig.ColorNodeIcon;
		ColorPathLine = mapColorConfig.ColorPathLine;
		AffectCompletedNodes = mapColorConfig.AffectCompletedNodes;
		AffectUnreachableNodes = mapColorConfig.AffectUnreachableNodes;
		CopyInto(Monster, mapColorConfig.Monster);
		CopyInto(Elite, mapColorConfig.Elite);
		CopyInto(Rest, mapColorConfig.Rest);
		CopyInto(Shop, mapColorConfig.Shop);
		CopyInto(Treasure, mapColorConfig.Treasure);
		CopyInto(Event, mapColorConfig.Event);
		CopyInto(Boss, mapColorConfig.Boss);
		CopyInto(Unknown, mapColorConfig.Unknown);
		CopyInto(Custom, mapColorConfig.Custom);
	}

	public void RestoreDefaults()
	{
		MapColorConfig mapColorConfig = CreateDefault();
		Enabled = mapColorConfig.Enabled;
		ColorNodeIcon = mapColorConfig.ColorNodeIcon;
		ColorPathLine = mapColorConfig.ColorPathLine;
		AffectCompletedNodes = mapColorConfig.AffectCompletedNodes;
		AffectUnreachableNodes = mapColorConfig.AffectUnreachableNodes;
		VerifyDiagnosticTintMapScreen = mapColorConfig.VerifyDiagnosticTintMapScreen;
		VerifyGodotPrint = mapColorConfig.VerifyGodotPrint;
		HotReloadConfigOnMap = mapColorConfig.HotReloadConfigOnMap;
		EnableNeowOptionExpansion = mapColorConfig.EnableNeowOptionExpansion;
		NeowDisplayedOptionCount = mapColorConfig.NeowDisplayedOptionCount;
		RouteAnalysisEnabled = mapColorConfig.RouteAnalysisEnabled;
		ShowLegendPanel = mapColorConfig.ShowLegendPanel;
		AllowLegendPanelDrag = mapColorConfig.AllowLegendPanelDrag;
		RouteRequireShopByDefault = mapColorConfig.RouteRequireShopByDefault;
		ModLanguageMode = mapColorConfig.ModLanguageMode;
		RouteScoreEliteWeight = mapColorConfig.RouteScoreEliteWeight;
		RouteScoreRestWeight = mapColorConfig.RouteScoreRestWeight;
		RouteScoreRestLowHpPerStepBonus = mapColorConfig.RouteScoreRestLowHpPerStepBonus;
		RouteScoreRestUpgradeTargetBonus = mapColorConfig.RouteScoreRestUpgradeTargetBonus;
		RouteScoreUnknownWeight = mapColorConfig.RouteScoreUnknownWeight;
		RouteScoreMonsterWeight = mapColorConfig.RouteScoreMonsterWeight;
		RouteScoreMonsterAct1Bonus = mapColorConfig.RouteScoreMonsterAct1Bonus;
		RouteScoreMonsterAct3Penalty = mapColorConfig.RouteScoreMonsterAct3Penalty;
		RouteScoreShopWeight = mapColorConfig.RouteScoreShopWeight;
		RouteScoreShopNoShopPenalty = mapColorConfig.RouteScoreShopNoShopPenalty;
		RouteScoreShopExtraBonus = mapColorConfig.RouteScoreShopExtraBonus;
		RouteScoreShopLateBonus = mapColorConfig.RouteScoreShopLateBonus;
		RouteScoreShopAffordableBonus = mapColorConfig.RouteScoreShopAffordableBonus;
		RouteScoreShopLowGoldPenalty = mapColorConfig.RouteScoreShopLowGoldPenalty;
		RouteScoreTreasureWeight = mapColorConfig.RouteScoreTreasureWeight;
		RouteScoreUnknownAct1MonsterOffset = mapColorConfig.RouteScoreUnknownAct1MonsterOffset;
		RouteScoreEliteRiskHpThreshold = mapColorConfig.RouteScoreEliteRiskHpThreshold;
		RouteScoreEliteRiskPenalty = mapColorConfig.RouteScoreEliteRiskPenalty;
		RouteScoreEliteSafeHpThreshold = mapColorConfig.RouteScoreEliteSafeHpThreshold;
		RouteScoreEliteSafeBonus = mapColorConfig.RouteScoreEliteSafeBonus;
		RouteScoreEliteAct1Penalty = mapColorConfig.RouteScoreEliteAct1Penalty;
		RouteScoreEliteNoRestPenalty = mapColorConfig.RouteScoreEliteNoRestPenalty;
		RouteScoreEliteRestBonus = mapColorConfig.RouteScoreEliteRestBonus;
		RouteScoreNoRestLowHpThreshold = mapColorConfig.RouteScoreNoRestLowHpThreshold;
		RouteScoreNoRestLowHpPenalty = mapColorConfig.RouteScoreNoRestLowHpPenalty;
		RouteScoreShopTimingFallbackWeight = mapColorConfig.RouteScoreShopTimingFallbackWeight;
		RouteScoreShopIdealTimingRatio = mapColorConfig.RouteScoreShopIdealTimingRatio;
		RouteScoreShopTimingWindow = mapColorConfig.RouteScoreShopTimingWindow;
		RouteScoreShopLateReasonThreshold = mapColorConfig.RouteScoreShopLateReasonThreshold;
		RouteScoreShopEarlyThreshold = mapColorConfig.RouteScoreShopEarlyThreshold;
		RouteScoreShopEarlyFullThreshold = mapColorConfig.RouteScoreShopEarlyFullThreshold;
		RouteScoreShopEarlyRange = mapColorConfig.RouteScoreShopEarlyRange;
		RouteScoreShopEarlyPenaltyVeryEarlyThreshold = mapColorConfig.RouteScoreShopEarlyPenaltyVeryEarlyThreshold;
		RouteScoreShopEarlyPenaltyMinVeryEarly = mapColorConfig.RouteScoreShopEarlyPenaltyMinVeryEarly;
		RouteScoreShopEarlyPenaltyMinEarly = mapColorConfig.RouteScoreShopEarlyPenaltyMinEarly;
		RouteScoreShopEarlyPenaltyBaseBonusVeryEarly = mapColorConfig.RouteScoreShopEarlyPenaltyBaseBonusVeryEarly;
		RouteScoreShopEarlyPenaltyBaseBonusEarly = mapColorConfig.RouteScoreShopEarlyPenaltyBaseBonusEarly;
		RouteScoreShopEarlyAffordabilityScale = mapColorConfig.RouteScoreShopEarlyAffordabilityScale;
		RouteScoreShopSingleAffordableBonus = mapColorConfig.RouteScoreShopSingleAffordableBonus;
		RouteScoreShopDiscountRelicBonus = mapColorConfig.RouteScoreShopDiscountRelicBonus;
		RoutePanelX = mapColorConfig.RoutePanelX;
		RoutePanelY = mapColorConfig.RoutePanelY;
		RoutePanelWidth = mapColorConfig.RoutePanelWidth;
		RoutePanelHeight = mapColorConfig.RoutePanelHeight;
		RoutePanelCollapsed = mapColorConfig.RoutePanelCollapsed;
		LegendPanelX = mapColorConfig.LegendPanelX;
		LegendPanelY = mapColorConfig.LegendPanelY;
		LegendPanelWidth = mapColorConfig.LegendPanelWidth;
		LegendPanelHeight = mapColorConfig.LegendPanelHeight;
		RouteStylePresetsSeeded = mapColorConfig.RouteStylePresetsSeeded;
		RouteStylePresetBuiltInSyncVersion = mapColorConfig.RouteStylePresetBuiltInSyncVersion;
		ActiveRouteStylePresetId = mapColorConfig.ActiveRouteStylePresetId;
		RouteStylePresets = mapColorConfig.RouteStylePresets.Select(Clone).ToList();
		ActiveRouteCustomPresetId = mapColorConfig.ActiveRouteCustomPresetId;
		RouteCustomPresets = mapColorConfig.RouteCustomPresets.Select(Clone).ToList();
		Monster = Clone(mapColorConfig.Monster);
		Elite = Clone(mapColorConfig.Elite);
		Rest = Clone(mapColorConfig.Rest);
		Shop = Clone(mapColorConfig.Shop);
		Treasure = Clone(mapColorConfig.Treasure);
		Event = Clone(mapColorConfig.Event);
		Boss = Clone(mapColorConfig.Boss);
		Unknown = Clone(mapColorConfig.Unknown);
		Custom = Clone(mapColorConfig.Custom);
	}

	private static RoomTypeColorSettings Clone(RoomTypeColorSettings s)
	{
		return new RoomTypeColorSettings
		{
			Color = s.Color,
			Alpha = s.Alpha,
			Brightness = s.Brightness
		};
	}

	private static void CopyInto(RoomTypeColorSettings target, RoomTypeColorSettings source)
	{
		target.Color = source.Color;
		target.Alpha = source.Alpha;
		target.Brightness = source.Brightness;
	}

	private static RouteCustomPreset Clone(RouteCustomPreset preset)
	{
		return new RouteCustomPreset
		{
			Id = preset.Id,
			Name = preset.Name,
			EliteScore = preset.EliteScore,
			RestScore = preset.RestScore,
			UnknownScore = preset.UnknownScore,
			MonsterScore = preset.MonsterScore,
			ShopScore = preset.ShopScore
		};
	}

	private static RouteStylePreset Clone(RouteStylePreset preset)
	{
		return new RouteStylePreset
		{
			Id = preset.Id,
			Name = preset.Name,
			EliteScore = preset.EliteScore,
			RestScore = preset.RestScore,
			RestLowHpPerStepBonus = preset.RestLowHpPerStepBonus,
			RestUpgradeTargetBonus = preset.RestUpgradeTargetBonus,
			UnknownScore = preset.UnknownScore,
			MonsterScore = preset.MonsterScore,
			ShopScore = preset.ShopScore,
			NoShopScore = preset.NoShopScore,
			ExtraShopScore = preset.ExtraShopScore,
			LateShopScore = preset.LateShopScore,
			AffordableShopScore = preset.AffordableShopScore,
			LowGoldShopScore = preset.LowGoldShopScore
		};
	}
}
