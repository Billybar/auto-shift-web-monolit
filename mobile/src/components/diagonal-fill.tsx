// mobile/src/components/diagonal-fill.tsx
import { StyleSheet } from 'react-native';
import Svg, { Polygon } from 'react-native-svg';

interface DiagonalFillProps {
    // The color of the top-left half, and of the bottom-right one
    colors: readonly [string, string];
}

/** Fills its parent with two colors split on the diagonal, corner to corner. The parent clips it (overflow-hidden). */
export function DiagonalFill({ colors: [first, second] }: DiagonalFillProps) {
    return (
        <Svg
            style={StyleSheet.absoluteFill}
            width="100%"
            height="100%"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            pointerEvents="none"
        >
            <Polygon points="0,0 100,0 0,100" fill={first} />
            <Polygon points="100,0 100,100 0,100" fill={second} />
        </Svg>
    );
}
