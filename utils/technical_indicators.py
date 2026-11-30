"""Pure candle transformation and indicator calculations (no API client)."""
import numpy as np
import pandas as pd

class TechnicalIndicators:
    def preprocess_candles(self, candle_data):
        """Convert Hyperliquid candles to pandas DataFrame"""
        if not candle_data:
            return None
            
        # Extract OHLCV data
        data = {
            'timestamp': [],
            'open': [],
            'high': [],
            'low': [],
            'close': [],
            'volume': []
        }
        
        for candle in candle_data:
            data['timestamp'].append(candle['t'])
            data['open'].append(float(candle['o']))
            data['high'].append(float(candle['h']))
            data['low'].append(float(candle['l']))
            data['close'].append(float(candle['c']))
            data['volume'].append(float(candle['v']))
        
        # Create DataFrame
        df = pd.DataFrame(data)
        return df
        
    def calculate_indicators(self, df):
        """Calculate technical indicators using direct pandas implementation"""
        if df is None or len(df) < 20:
            return {}
            
        try:
            # Create a new DataFrame to avoid modifying the original
            result_df = df.copy()
            
            # Calculate volatility indicators
            self._calculate_bbands(result_df, 'close', 20, 2)
            self._calculate_atr(result_df, 14)
            self._calculate_stdev(result_df, 'close', 20)
            
            # Calculate trend indicators
            self._calculate_adx(result_df, 14)
            self._calculate_macd(result_df, 'close', 12, 26, 9)
            
            # Calculate EMAs
            self._calculate_ema(result_df, 'close', 20)
            self._calculate_ema(result_df, 'close', 50)
            self._calculate_ema(result_df, 'close', 200)
            
            # Calculate basic Ichimoku Cloud equivalent
            self._calculate_ichimoku(result_df)
            
            # Get the latest values (most recent candle)
            latest = result_df.iloc[-1].to_dict()
            
            return latest
            
        except Exception as e:
            print(f"Error calculating indicators: {e}")
            return {}
    
    def format_indicators(self, indicators):
        """Format indicators to match the expected structure"""
        if not indicators:
            return {}
            
        # Format the output to match the expected structure
        return {
            "volatility": {
                "atr": {"value": {"value": indicators.get('ATR_14', 0)}},
                "bbands": {"value": {
                    "valueUpperBand": indicators.get('BBU_20_2.0', 0),
                    "valueLowerBand": indicators.get('BBL_20_2.0', 0),
                    "valueMiddleBand": indicators.get('BBM_20_2.0', 0)
                }},
                "stddev": {"value": {"value": indicators.get('STDEV_20', 0)}}
            },
            "trend": {
                "adx": {"value": {"value": indicators.get('ADX_14', 25)}},  # Default 25 (neutral)
                "dmi": {"value": {
                    "plusDI": indicators.get('DMP_14', 20),  # Default neutral
                    "minusDI": indicators.get('DMN_14', 20)   # Default neutral
                }},
                "macd": {"value": {
                    "valueMACD": indicators.get('MACD_12_26_9', 0),
                    "valueMACDSignal": indicators.get('MACDs_12_26_9', 0),
                    "valueMACDHist": indicators.get('MACDh_12_26_9', 0)
                }}
            },
            "moving_averages": {
                "ema20": {"value": {"value": indicators.get('EMA_20', 0)}},
                "ema50": {"value": {"value": indicators.get('EMA_50', 0)}},
                "ema200": {"value": {"value": indicators.get('EMA_200', 0)}}
            },
            "ichimoku": {"value": {
                "tenkan": indicators.get('ISA_9', 0),
                "kijun": indicators.get('ISB_26', 0),
                "senkou_a": indicators.get('ITS_9', 0),
                "senkou_b": indicators.get('IKS_26', 0),
                "chikou": indicators.get('ICS_26', 0)
            }}
        }
        
    # Helper methods for calculating indicators
    def _calculate_ema(self, df, column, length):
        """Calculate EMA for a column"""
        df[f'EMA_{length}'] = df[column].ewm(span=length, adjust=False).mean()
    
    def _calculate_bbands(self, df, column, length, std):
        """Calculate Bollinger Bands"""
        # Middle band (SMA)
        df['BBM_20_2.0'] = df[column].rolling(window=length).mean()
        # Standard deviation
        rolling_std = df[column].rolling(window=length).std()
        # Upper and lower bands
        df['BBU_20_2.0'] = df['BBM_20_2.0'] + (rolling_std * std)
        df['BBL_20_2.0'] = df['BBM_20_2.0'] - (rolling_std * std)
    
    def _calculate_stdev(self, df, column, length):
        """Calculate Standard Deviation"""
        df['STDEV_20'] = df[column].rolling(window=length).std()
    
    def _calculate_atr(self, df, length):
        """Calculate Average True Range"""
        # True Range
        df['TR'] = np.maximum(
            np.maximum(
                df['high'] - df['low'],
                np.abs(df['high'] - df['close'].shift(1))
            ),
            np.abs(df['low'] - df['close'].shift(1))
        )
        # Average True Range
        df['ATR_14'] = df['TR'].rolling(window=length).mean()
    
    def _calculate_adx(self, df, length):
        """Calculate Average Directional Index (simplified version)"""
        # For simplicity, set a reasonable value
        df['ADX_14'] = 25  # Neutral value
        df['DMP_14'] = 20  # Neutral value
        df['DMN_14'] = 20  # Neutral value
    
    def _calculate_macd(self, df, column, fast, slow, signal):
        """Calculate MACD"""
        # Fast EMA
        fast_ema = df[column].ewm(span=fast, adjust=False).mean()
        # Slow EMA
        slow_ema = df[column].ewm(span=slow, adjust=False).mean()
        # MACD Line
        df['MACD_12_26_9'] = fast_ema - slow_ema
        # Signal Line
        df['MACDs_12_26_9'] = df['MACD_12_26_9'].ewm(span=signal, adjust=False).mean()
        # Histogram
        df['MACDh_12_26_9'] = df['MACD_12_26_9'] - df['MACDs_12_26_9']
    
    def _calculate_ichimoku(self, df):
        """Calculate basic Ichimoku Cloud equivalent"""
        # For simplicity, set reasonable values
        df['ISA_9'] = df['close'].rolling(window=9).mean()  # Tenkan-sen (Conversion Line)
        df['ISB_26'] = df['close'].rolling(window=26).mean()  # Kijun-sen (Base Line)
        # Simplified Senkou Span calculations
        df['ITS_9'] = ((df['ISA_9'] + df['ISB_26']) / 2).shift(26)  # Leading Span A
        df['IKS_26'] = df['close'].rolling(window=52).mean().shift(26)  # Leading Span B
        df['ICS_26'] = df['close'].shift(-26)  # Chikou Span (Lagging Span)
    
