import React, { useState } from 'react';
import {
  View,
  Text,
  TextInput,
  TouchableOpacity,
  ActivityIndicator,
  TouchableWithoutFeedback,
  Keyboard
} from 'react-native';
import { KeyboardAvoidingView } from 'react-native-keyboard-controller';
import { useForm, Controller } from 'react-hook-form';
import { useRouter } from 'expo-router';
import { User, Lock, Eye, EyeOff } from 'lucide-react-native';
import { loginUser } from '../../../api/auth';
import { logError, toAppError } from '../../../api/errors';
import { useAuth } from '../../hooks/useAuth';
import { openPrivacyPolicy, openSupport } from '../../constants/links';
import { InlineAlert } from '../../components/ui/inline-alert';

// Define the expected form fields strictly
interface LoginFormData {
  username: string;
  password: string;
}

export default function LoginScreen() {
  const router = useRouter();
  const { login } = useAuth(); // <-- Extract login function from Context
  const [showPassword, setShowPassword] = useState(false);
  // Why the last attempt failed, shown above the submit button until the next attempt
  const [formError, setFormError] = useState<string | null>(null);

  // Initialize react-hook-form variables
  const { control, handleSubmit, formState: { errors, isSubmitting } } = useForm<LoginFormData>({
    defaultValues: {
      username: '',
      password: '',
    }
  });

  // Handle the authentication request
  const onSubmit = async (data: LoginFormData) => {
    setFormError(null);
    try {
      // Used the extracted API function
      const response = await loginUser(data.username, data.password);

      // Pass the token to AuthContext, which handles storage and JWT decoding
      // Note: Assuming loginUser returns the data object directly (response.access_token)
      await login(response.access_token);
      
      // Navigate to the main tabs application flow
      router.replace('/(tabs)');
      
    } catch (error) {
      // logError leaves out the request, which here carries the password
      logError('Login error:', error);
      // Only a 401 means wrong credentials, and a 429 too many of them; offline or a server error is explained as such
      setFormError(toAppError(error, {
        byStatus: {
          401: 'אימייל או סיסמה אינם נכונים.',
          429: 'בוצעו יותר מדי ניסיונות התחברות שגויים. נסה שוב בעוד כרבע שעה.',
        },
      }).message);
    }
  };

  return (
    // keyboard-controller's KeyboardAvoidingView works on Android edge-to-edge (the built-in one doesn't)
    <KeyboardAvoidingView
      behavior="padding"
      className="flex-1 bg-gray-50"
    >
      <TouchableWithoutFeedback onPress={Keyboard.dismiss}>
        <View className="flex-1 justify-center px-6">
          <View className="mb-10 items-center">
            <Text className="text-4xl font-bold text-blue-600 mb-2">Auto Shift</Text>
            <Text className="text-base text-gray-500">פורטל עובדים</Text>
          </View>

          <View className="space-y-5">
            {/* Username Field */}
            <View>
              <Controller
                control={control}
                rules={{ required: 'אנא הזן אימייל' }}
                render={({ field: { onChange, onBlur, value } }) => (
                  <View className={`flex-row items-center bg-white border rounded-xl px-4 h-14 ${errors.username ? 'border-red-500' : 'border-gray-300'}`}>
                    <User color="#9ca3af" size={20} />
                    <TextInput
                      className="flex-1 px-3 text-right text-gray-900"
                      onBlur={onBlur}
                      onChangeText={onChange}
                      value={value}
                      placeholder="אימייל"
                      autoCapitalize="none"
                      autoCorrect={false}
                      // Lets the iOS/Android password manager save and fill the login
                      keyboardType="email-address"
                      autoComplete="username"
                    />
                  </View>
                )}
                name="username"
              />
              {errors.username && <Text className="text-red-500 text-xs mt-1 text-right">{errors.username.message}</Text>}
            </View>

            {/* Password Field */}
            <View>
              <Controller
                control={control}
                rules={{ required: 'אנא הזן סיסמה' }}
                render={({ field: { onChange, onBlur, value } }) => (
                  <View className={`flex-row items-center bg-white border rounded-xl px-4 h-14 ${errors.password ? 'border-red-500' : 'border-gray-300'}`}>
                    <Lock color="#9ca3af" size={20} />
                    <TextInput
                      className="flex-1 px-3 text-right text-gray-900"
                      onBlur={onBlur}
                      onChangeText={onChange}
                      value={value}
                      placeholder="סיסמה"
                      secureTextEntry={!showPassword}
                      autoCapitalize="none"
                      autoComplete="current-password"
                    />
                    <TouchableOpacity onPress={() => setShowPassword(!showPassword)} className="p-2 -mr-2">
                      {showPassword ? <EyeOff color="#9ca3af" size={20} /> : <Eye color="#9ca3af" size={20} />}
                    </TouchableOpacity>
                  </View>
                )}
                name="password"
              />
              {errors.password && <Text className="text-red-500 text-xs mt-1 text-right">{errors.password.message}</Text>}
            </View>
            
            {/*Link to the password reset page */}
            <View className="flex-row justify-start mt-2">
              <TouchableOpacity onPress={() => router.push('/reset-password')}>
                <Text className="text-sm font-medium text-blue-600">שכחתי סיסמא</Text>
              </TouchableOpacity>
            </View>

            {formError && <InlineAlert variant="error" className="mt-4">{formError}</InlineAlert>}

            {/* Submit Button */}
            <TouchableOpacity
              className="w-full bg-blue-600 h-14 rounded-xl items-center justify-center mt-4 shadow-sm shadow-blue-200"
              onPress={() => handleSubmit(onSubmit)()}
              disabled={isSubmitting}
            >
              {isSubmitting ? (
                <ActivityIndicator color="#ffffff" />
              ) : (
                <Text className="text-white font-semibold text-lg">היכנס למערכת</Text>
              )}
            </TouchableOpacity>

            {/* Support and privacy policy (open the public web pages) */}
            <View className="flex-row justify-center gap-6 mt-6">
              <TouchableOpacity onPress={openSupport}>
                <Text className="text-xs text-gray-500 underline">תמיכה</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={openPrivacyPolicy}>
                <Text className="text-xs text-gray-500 underline">מדיניות פרטיות</Text>
              </TouchableOpacity>
            </View>
          </View>
        </View>
      </TouchableWithoutFeedback>
    </KeyboardAvoidingView>
  );
}