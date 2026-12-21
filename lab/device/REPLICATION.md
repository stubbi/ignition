# Does the fixed channel recur on the third cohort?

This secondary check is separate from the forecast, model selection and score. The first 24 shots suggested a local temperature feature that strengthens during heating. Before inspecting third-cohort data we expect the median excess at zero-based AIR bin 124 in the forecast window to exceed 5 °C and the absolute median pre-pulse excess to be below 1 °C. These are descriptive replication thresholds based on the earlier analysis. They have no bearing on whether any heat forecast passes.

Use all eight mast-air-thermal discharges, only after their public score. Apply the same local contrast as in diagnosis.py at 60c2654, namely the temperature at bin 124 less the average of bins 123 and 125. Use the same first 32 finite pre-zero frames and all ten scored frames for each discharge. Report every contrast, the radius, available saturation counts and the location of the heat-flux maximum. As a location control, rank bin 124 by signed temperature contrast among **all** interior bins in each hot window. Report missing channels or shots explicitly. No substitutions.

A recurrence would favour an effect tied to a location in the camera coordinates. It cannot distinguish true surface heating from emissivity or a camera response without independent evidence.
