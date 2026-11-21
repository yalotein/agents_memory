// Modified by agents-memory; see ragflow/UPSTREAM.md
import { DataFlowSelect } from '@/components/data-pipeline-select';
import { Button } from '@/components/ui/button';
import sonnerMessage from '@/components/ui/message';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import Divider from '@/components/ui/divider';
import { Form } from '@/components/ui/form';
import { FormLayout } from '@/constants/form';
import {
  DocumentParserType,
  ParseType,
  RunningStatus,
} from '@/constants/knowledge';
import { PermissionRole } from '@/constants/permission';
import { useFetchAppConf } from '@/hooks/logic-hooks';
import { useUpdateKnowledge } from '@/hooks/use-knowledge-request';
import { IConnector, IDataset } from '@/interfaces/database/dataset';
import { useDataSourceInfo } from '@/pages/user-setting/data-source/constant';
import { IDataSourceBase } from '@/pages/user-setting/data-source/interface';
import { zodResolver } from '@hookform/resolvers/zod';
import { createContext, useEffect, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';
import { z } from 'zod/v3';
import { ChunkMethodForm } from './chunk-method-form';
import ChunkMethodLearnMore from './chunk-method-learn-more';
import LinkDataSource, {
  IDataSourceNodeProps,
} from './components/link-data-source';
import { ParseTypeItem } from '@/components/parse-type-form-field';
import { MainContainer } from './configuration-form-container';
import { ChunkMethodItem } from './configuration/common-item';
import { formSchema } from './form-schema';
import { GeneralForm } from './general-form';
import { useFetchKnowledgeConfigurationOnMount } from './hooks';
import { SavingButton } from './saving-button';
const enum DocumentType {
  DeepDOC = 'DeepDOC',
  PlainText = 'Plain Text',
}
export const DataSetContext = createContext<{
  loading: boolean;
  knowledgeDetails: IDataset;
}>({ loading: false, knowledgeDetails: {} as IDataset });

export default function DatasetSettings() {
  const { t } = useTranslation();
  const { id: kb_id } = useParams();
  const { saveKnowledgeConfiguration, loading: submitLoading } =
    useUpdateKnowledge();

  const form = useForm<z.infer<typeof formSchema>>({
    resolver: zodResolver(formSchema) as never,
    defaultValues: {
      name: '',
      chunk_method: DocumentParserType.Naive,
      permission: PermissionRole.Me,
      language: 'English',
      parser_config: {
        layout_recognize: DocumentType.DeepDOC,
        chunk_token_num: 512,
        delimiter: `\n`,
        enable_children: false,
        children_delimiter: `\n`,
        auto_keywords: 0,
        auto_questions: 0,
        html4excel: false,
        topn_tags: 3,
        image_table_context_window: 0,
        overlapped_percent: 0,
        // MinerU-specific defaults
        mineru_parse_method: 'auto',
        mineru_formula_enable: true,
        mineru_table_enable: true,
        mineru_lang: 'English',
        metadata: {
          type: 'object',
          properties: {},
          additionalProperties: false,
        },
        built_in_metadata: [],
        enable_metadata: false,
        llm_id: '',
      },
      pipeline_id: '',
      parse_type: ParseType.BuiltIn,
      pagerank: 0,
      connectors: [],
    },
  });
  const { dataSourceInfo } = useDataSourceInfo();
  const appConf = useFetchAppConf();
  const { knowledgeDetails, loading: datasetSettingLoading } =
    useFetchKnowledgeConfigurationOnMount(form);
  // const [pipelineData, setPipelineData] = useState<IDataPipelineNodeProps>();
  const [sourceData, setSourceData] = useState<IDataSourceNodeProps[]>();

  useEffect(() => {
    if (knowledgeDetails) {
      // const data: IDataPipelineNodeProps = {
      //   id: knowledgeDetails.pipeline_id,
      //   name: knowledgeDetails.pipeline_name,
      //   avatar: knowledgeDetails.pipeline_avatar,
      //   linked: true,
      // };
      // setPipelineData(data);

      const source_data: IDataSourceNodeProps[] = (
        knowledgeDetails?.connectors ?? []
      ).map((connector: IConnector) => {
        return {
          ...connector,
          icon:
            dataSourceInfo[connector.source as keyof typeof dataSourceInfo]
              ?.icon || '',
        };
      });

      setSourceData(source_data);

      form.setValue(
        'parse_type',
        knowledgeDetails.pipeline_id ? ParseType.Pipeline : ParseType.BuiltIn,
      );
      form.setValue('pipeline_id', knowledgeDetails.pipeline_id || '');
    }
  }, [knowledgeDetails, form, dataSourceInfo]);

  async function onSubmit(data: z.infer<typeof formSchema>) {
    try {
      const parserConfig: Record<string, any> = data.parser_config ?? {};
      const values = {
        ...data,
        pipeline_id:
          data.parse_type === ParseType.BuiltIn ? null : data.pipeline_id,
        chunk_method:
          data.parse_type === ParseType.BuiltIn ? data.chunk_method : null,
      };

      await saveKnowledgeConfiguration({
        kb_id,
        ...values,
        parser_config: {
          ...parserConfig,
          image_table_context_window: parserConfig.image_table_context_window,
          image_context_size: parserConfig.image_table_context_window,
          table_context_size: parserConfig.image_table_context_window,
          // Unset children delimiter if this option is not enabled.
          children_delimiter: parserConfig.enable_children
            ? parserConfig.children_delimiter
            : '',
        },
      });
    } catch (error) {
      sonnerMessage.error(
        error instanceof Error
          ? error.message
          : 'Failed to save knowledge base settings',
      );
    }
  }
  // const handleLinkOrEditSubmit = (
  //   data: IDataPipelineSelectNode | undefined,
  // ) => {
  //   console.log('🚀 ~ DatasetSettings ~ data:', data);
  //   if (data) {
  //     setPipelineData(data);
  //     form.setValue('pipeline_id', data.id || '');
  //     // form.setValue('pipeline_name', data.name || '');
  //     // form.setValue('pipeline_avatar', data.avatar || '');
  //   }
  // };

  const handleLinkOrEditSubmit = (data: IDataSourceBase[] | undefined) => {
    if (data) {
      const connectors = data.map((connector) => {
        return {
          ...connector,
          status: RunningStatus.UNSTART,
          auto_parse: '1' as const,
          icon:
            dataSourceInfo[connector.source as keyof typeof dataSourceInfo]
              ?.icon || '',
        };
      });
      setSourceData(connectors as IDataSourceNodeProps[]);
      form.setValue('connectors', connectors || []);
      // form.setValue('pipeline_name', data.name || '');
      // form.setValue('pipeline_avatar', data.avatar || '');
    }
  };

  const parseType = useWatch({
    control: form.control,
    name: 'parse_type',
    defaultValue: knowledgeDetails.pipeline_id
      ? ParseType.Pipeline
      : ParseType.BuiltIn,
  });
  const selectedTag = useWatch({
    name: 'chunk_method',
    control: form.control,
  });

  useEffect(() => {
    if (parseType === ParseType.BuiltIn) {
      form.setValue('pipeline_id', '');
    } else {
      form.setValue('chunk_method', DocumentParserType.Naive);
    }
  }, [parseType, form]);

  const unbindFunc = (data: IDataSourceBase) => {
    if (data) {
      const connectors = sourceData?.filter((connector) => {
        return connector.id !== data.id;
      });
      setSourceData(connectors as IDataSourceNodeProps[]);
      form.setValue('connectors', connectors || []);
      // form.setValue('pipeline_name', data.name || '');
      // form.setValue('pipeline_avatar', data.avatar || '');
    }
  };
  const handleAutoParse = ({
    source_id,
    isAutoParse,
  }: {
    source_id: string;
    isAutoParse: boolean;
  }) => {
    if (source_id) {
      const connectors = sourceData?.map((connector) => {
        if (connector.id === source_id) {
          return {
            ...connector,
            auto_parse: isAutoParse ? '1' : '0',
          };
        }
        return connector;
      });
      setSourceData(connectors as IDataSourceNodeProps[]);
      form.setValue('connectors', connectors || []);
    }
  };

  return (
    <div className="pr-5 pb-5">
      <Card className="p-0 h-full flex flex-col bg-transparent shadow-none">
        <CardHeader className="p-5 border-b-0.5 border-border-button">
          <header>
            <CardTitle as="h1">{t('knowledgeDetails.configuration')}</CardTitle>

            <CardDescription>
              {t('knowledgeConfiguration.titleDescription')}
            </CardDescription>

            {/* <Button>Save as Preset</Button> */}
          </header>
        </CardHeader>

        <CardContent className="p-0 flex-1 h-0 flex divide-x-0.5">
          <DataSetContext.Provider
            value={{
              loading: datasetSettingLoading,
              knowledgeDetails: knowledgeDetails,
            }}
          >
            <Form {...form}>
              <form
                onSubmit={form.handleSubmit(onSubmit)}
                className="flex flex-col"
              >
                <div className="flex-1 h-0 w-[768px] px-5 pt-5 overflow-y-auto scrollbar-auto">
                  <MainContainer className="text-text-secondary">
                    <div className="text-base font-medium text-text-primary">
                      {t('knowledgeConfiguration.baseInfo')}
                    </div>
                    <GeneralForm></GeneralForm>

                    <Divider />
                    <div className="text-base font-medium text-text-primary">
                      {t('knowledgeConfiguration.dataPipeline')}
                    </div>
                    <ParseTypeItem line={1} name="parse_type" />
                    {parseType === ParseType.BuiltIn && (
                      <ChunkMethodItem
                        line={1}
                        name="chunk_method"
                      ></ChunkMethodItem>
                    )}
                    {parseType === ParseType.Pipeline && (
                      <DataFlowSelect
                        isMult={false}
                        showToDataPipeline={true}
                        formFieldName="pipeline_id"
                        layout={FormLayout.Horizontal}
                      />
                    )}

                    {parseType === ParseType.BuiltIn && <ChunkMethodForm />}

                    {/* <LinkDataPipeline
                    data={pipelineData}
                    handleLinkOrEditSubmit={handleLinkOrEditSubmit}
                  /> */}
                    {/* Member mode: /connectors is gateway-denied; wait for conf.json. */}
                    {appConf.appName && !appConf.workbenchUrl && (
                      <>
                        <Divider />
                        <LinkDataSource
                          data={sourceData}
                          handleLinkOrEditSubmit={handleLinkOrEditSubmit}
                          unbindFunc={unbindFunc}
                          handleAutoParse={handleAutoParse}
                        />
                      </>
                    )}
                  </MainContainer>
                </div>

                <div className="p-5 text-right items-center flex justify-end gap-3 w-[768px]">
                  <Button
                    type="reset"
                    variant="transparent"
                    onClick={() => {
                      form.reset();
                    }}
                  >
                    {t('knowledgeConfiguration.cancel')}
                  </Button>

                  <SavingButton loading={submitLoading} />
                </div>
              </form>
            </Form>
          </DataSetContext.Provider>

          <div className="flex-1 p-5 overflow-auto">
            {parseType === ParseType.BuiltIn && (
              <ChunkMethodLearnMore parserId={selectedTag} />
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
