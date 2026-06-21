//+------------------------------------------------------------------+
//| Sample EA with groups and sinput                                 |
//+------------------------------------------------------------------+
#include "SampleInputs.mqh"

enum ENUM_MODE { MODE_A=0, MODE_B=1 };

input group "Risk"
input double RiskPct = 1.0;
sinput int    MagicNumber = 12345;

input group "Strategy"
input ENUM_MODE TradeMode = MODE_A;
input bool   UseTrail = true;

// not an input: input comment trap
