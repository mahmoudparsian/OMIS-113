# US Flight Delays Data

US Flight Delays data for 2025 can be downloaded from the follwing link:

`https://mapreduce4hackers.com/data/us_flight_delays_2025/flight_delays_2025.zip`

# ZIP Content
The zip file has 12 csv files:

| **File** | **Lines** | **Size (Bytes)** |
|---|---|---|
| `flight_delays_2025_01.csv` | 539,748 | 107,383,827 |
| `flight_delays_2025_02.csv` | 504,885 | 101,200,619 |
| `flight_delays_2025_03.csv` | 600,873 | 120,401,807 |
| `flight_delays_2025_04.csv` | 583,951 | 117,083,303 |
| `flight_delays_2025_05.csv` | 605,649 | 121,879,631 |
| `flight_delays_2025_06.csv` | 611,576 | 123,495,301 |
| `flight_delays_2025_07.csv` | 631,429 | 127,238,354 |
| `flight_delays_2025_08.csv` | 602,379 | 121,024,778 |
| `flight_delays_2025_09.csv` | 562,440 | 112,437,450 |
| `flight_delays_2025_10.csv` | 605,845 | 122,242,456 |
| `flight_delays_2025_11.csv` | 570,551 | 114,521,143 |
| `flight_delays_2025_12.csv` | 582,305 | 118,095,085 |
| **Total** | **7,001,631** | **1,407,003,754** |

# Sample 10 Rows

```
% head flight_delays_2025_01.csv
Year,Quarter,Month,DayofMonth,DayOfWeek,FlightDate,Reporting_Airline,Flight_Number_Reporting_Airline,Origin,OriginCityName,OriginState,Dest,DestCityName,DestState,CRSDepTime,DepTime,DepDelay,DepDelayMinutes,DepDel15,TaxiOut,WheelsOff,WheelsOn,TaxiIn,CRSArrTime,ArrTime,ArrDelay,ArrDelayMinutes,ArrDel15,Cancelled,CancellationCode,Diverted,CRSElapsedTime,ActualElapsedTime,AirTime,Distance,CarrierDelay,WeatherDelay,NASDelay,SecurityDelay,LateAircraftDelay
2025,1,1,1,3,2025-01-01,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0659,0656,-3.00,0.00,0.00,23.00,0719,1004,9.00,1020,1013,-7.00,0.00,0.00,0.00,,0.00,381.00,377.00,345.00,2475.00,,,,,
2025,1,1,2,4,2025-01-02,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0659,0652,-7.00,0.00,0.00,30.00,0722,1015,7.00,1020,1022,2.00,2.00,0.00,0.00,,0.00,381.00,390.00,353.00,2475.00,,,,,
2025,1,1,3,5,2025-01-03,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0659,0652,-7.00,0.00,0.00,13.00,0705,0952,11.00,1020,1003,-17.00,0.00,0.00,0.00,,0.00,381.00,371.00,347.00,2475.00,,,,,
2025,1,1,4,6,2025-01-04,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0700,0653,-7.00,0.00,0.00,24.00,0717,1006,10.00,1026,1016,-10.00,0.00,0.00,0.00,,0.00,386.00,383.00,349.00,2475.00,,,,,
2025,1,1,5,7,2025-01-05,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0659,0655,-4.00,0.00,0.00,26.00,0721,1008,5.00,1020,1013,-7.00,0.00,0.00,0.00,,0.00,381.00,378.00,347.00,2475.00,,,,,
2025,1,1,6,1,2025-01-06,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0659,0703,4.00,4.00,0.00,28.00,0731,1003,9.00,1020,1012,-8.00,0.00,0.00,0.00,,0.00,381.00,369.00,332.00,2475.00,,,,,
2025,1,1,7,2,2025-01-07,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0700,0655,-5.00,0.00,0.00,15.00,0710,0944,11.00,1035,0955,-40.00,0.00,0.00,0.00,,0.00,395.00,360.00,334.00,2475.00,,,,,
2025,1,1,8,3,2025-01-08,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0700,0652,-8.00,0.00,0.00,21.00,0713,0933,10.00,1035,0943,-52.00,0.00,0.00,0.00,,0.00,395.00,351.00,320.00,2475.00,,,,,
2025,1,1,9,4,2025-01-09,AA,1,JFK,"New York, NY",NY,LAX,"Los Angeles, CA",CA,0659,0654,-5.00,0.00,0.00,17.00,0711,0935,7.00,1028,0942,-46.00,0.00,0.00,0.00,,0.00,389.00,348.00,324.00,2475.00,,,,,
```
